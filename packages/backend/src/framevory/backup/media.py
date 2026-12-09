import asyncio
import hashlib
import json
import os
import tempfile
from dataclasses import asdict, dataclass
from pathlib import Path, PurePosixPath

from framevory.storage.s3 import S3Bucket, UploadedPart

MANIFEST = "media-manifest.json"
OBJECTS = "objects"
PART_BYTES = 64 * 1024 * 1024
READ_BYTES = 1024 * 1024
CONTENT_TYPE = "application/octet-stream"


class MediaMirrorError(RuntimeError):
    """Raised when the media mirror is incomplete, altered or unsafe."""


@dataclass(frozen=True)
class MediaEntry:
    """One object of the managed bucket and the checksum of its copy."""

    key: str
    size: int
    sha256: str
    etag: str


@dataclass(frozen=True)
class MirrorResult:
    """What one export or import changed."""

    copied: int = 0
    kept: int = 0
    removed: int = 0


def object_path(root: Path, key: str) -> Path:
    """Map an object key to a file of the mirror; refuse keys that leave it."""
    parts = PurePosixPath(key).parts
    if not key or "/".join(parts) != key or ".." in parts or "\\" in key or "\x00" in key:
        raise MediaMirrorError(f"The object key {key!r} cannot be mirrored")
    return root.joinpath(OBJECTS, *parts)


def read_manifest(root: Path) -> dict[str, MediaEntry]:
    """Return the entries of the mirror manifest, or none before the first export."""
    path = root / MANIFEST
    if not path.is_file():
        return {}
    entries = [MediaEntry(**item) for item in json.loads(path.read_text(encoding="utf-8"))]
    return {entry.key: entry for entry in entries}


def _write_manifest(root: Path, entries: dict[str, MediaEntry]) -> None:
    """Replace the manifest in one step, in key order."""
    items = [asdict(entries[key]) for key in sorted(entries)]
    handle, temporary = tempfile.mkstemp(dir=root, prefix=f".{MANIFEST}.")
    with os.fdopen(handle, "w", encoding="utf-8") as stream:
        json.dump(items, stream, indent=1)
    Path(temporary).replace(root / MANIFEST)


def file_sha256(path: Path) -> str:
    """Return the SHA-256 of a file."""
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        while chunk := stream.read(READ_BYTES):
            digest.update(chunk)
    return digest.hexdigest()


async def _download(bucket: S3Bucket, key: str, size: int, path: Path) -> str:
    """Copy one object to its file through a temporary file and return its SHA-256."""
    path.parent.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha256()
    written = 0
    handle, temporary = tempfile.mkstemp(dir=path.parent, prefix=".part.")
    try:
        with os.fdopen(handle, "wb") as stream:
            async for chunk in bucket.stream(key):
                stream.write(chunk)
                digest.update(chunk)
                written += len(chunk)
        if written != size:
            raise MediaMirrorError(f"The object {key!r} changed during the copy")
        _place(temporary, path)
    except BaseException:
        _place(temporary, None)
        raise
    return digest.hexdigest()


def _place(temporary: str, path: Path | None) -> None:
    """Move a finished copy to its file, or drop it without a file."""
    if path is None:
        Path(temporary).unlink(missing_ok=True)
    else:
        Path(temporary).replace(path)


def _has_copy(path: Path, size: int) -> bool:
    """Return whether the mirror holds a file of the expected size."""
    return path.is_file() and path.stat().st_size == size


def _open_mirror(root: Path) -> dict[str, MediaEntry]:
    """Create the mirror folder and return its manifest entries."""
    root.mkdir(parents=True, exist_ok=True)
    return read_manifest(root)


def _remove_extra(root: Path, keys: set[str]) -> int:
    """Delete mirrored files whose objects are gone, then empty folders."""
    objects = root / OBJECTS
    removed = 0
    if not objects.is_dir():
        return 0
    for path in sorted(objects.rglob("*"), reverse=True):
        if path.is_file() and path.relative_to(objects).as_posix() not in keys:
            path.unlink()
            removed += 1
        elif path.is_dir() and not any(path.iterdir()):
            path.rmdir()
    return removed


async def export_media(bucket: S3Bucket, root: Path) -> MirrorResult:
    """Mirror the bucket into a folder; unchanged objects are not copied again."""
    previous = await asyncio.to_thread(_open_mirror, root)
    entries: dict[str, MediaEntry] = {}
    copied = kept = 0
    async for key, size, etag, _ in bucket.iter_keys():
        path = object_path(root, key)
        old = previous.get(key)
        same = old is not None and old.size == size and old.etag == etag
        if same and old is not None and _has_copy(path, size):
            entries[key] = old
            kept += 1
            continue
        entries[key] = MediaEntry(key, size, await _download(bucket, key, size, path), etag)
        copied += 1
    removed = await asyncio.to_thread(_remove_extra, root, set(entries))
    await asyncio.to_thread(_write_manifest, root, entries)
    return MirrorResult(copied, kept, removed)


def verify_mirror(root: Path) -> dict[str, MediaEntry]:
    """Check every mirrored file against the manifest before anything is uploaded."""
    if not (root / MANIFEST).is_file():
        raise MediaMirrorError("The media manifest is missing")
    entries = read_manifest(root)
    for entry in entries.values():
        path = object_path(root, entry.key)
        if not path.is_file() or path.stat().st_size != entry.size:
            raise MediaMirrorError(f"The copy of {entry.key!r} is missing or incomplete")
        if file_sha256(path) != entry.sha256:
            raise MediaMirrorError(f"The copy of {entry.key!r} does not match its checksum")
    return entries


async def _upload(bucket: S3Bucket, key: str, path: Path) -> None:
    """Store one file, in parts when it is large."""
    size = await asyncio.to_thread(os.path.getsize, path)
    if size <= PART_BYTES:
        await bucket.put(key, await asyncio.to_thread(path.read_bytes), CONTENT_TYPE)
        return
    upload_id = await bucket.create_multipart(key, CONTENT_TYPE)
    parts: list[UploadedPart] = []
    try:
        with path.open("rb") as stream:
            while chunk := stream.read(PART_BYTES):
                number = len(parts) + 1
                parts.append(
                    UploadedPart(number, await bucket.upload_part(key, upload_id, number, chunk))
                )
        await bucket.complete_multipart(key, upload_id, parts)
    except BaseException:
        await bucket.abort_multipart(key, upload_id)
        raise


async def import_media(bucket: S3Bucket, root: Path, *, delete_extra: bool) -> MirrorResult:
    """Upload a verified mirror; objects of the same size stay, extra ones go on request."""
    entries = await asyncio.to_thread(verify_mirror, root)
    await bucket.ensure_exists()
    existing = {key: size async for key, size, _, _ in bucket.iter_keys()}
    copied = kept = removed = 0
    for key, entry in sorted(entries.items()):
        if existing.get(key) == entry.size:
            kept += 1
            continue
        await _upload(bucket, key, object_path(root, key))
        copied += 1
    if delete_extra:
        for key in sorted(set(existing) - set(entries)):
            await bucket.delete(key)
            removed += 1
    return MirrorResult(copied, kept, removed)
