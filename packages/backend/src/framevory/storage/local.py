import asyncio
import os
import stat
from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath

from framevory.common.errors import InvalidInputError
from framevory.storage.media_types import media_type_for
from framevory.storage.ports import (
    STREAM_CHUNK_BYTES,
    ByteRange,
    Capabilities,
    ObjectInfo,
    ObjectNotFoundError,
    StorageUnavailableError,
)

MAX_RELATIVE_PATH = 4096


class PathEscapeError(InvalidInputError):
    """A path is absolute, contains parent references or leaves its root."""

    code = "path_escape"


@dataclass(frozen=True)
class _Entry:
    """A directory entry read without following symbolic links."""

    name: str
    is_dir: bool
    is_file: bool
    size: int
    mtime_ns: int


def relative_parts(value: str) -> tuple[str, ...]:
    """Split a relative POSIX path and refuse anything that could leave its root."""
    if not value or len(value) > MAX_RELATIVE_PATH or "\x00" in value or "\\" in value:
        raise PathEscapeError("The path is not a valid relative path")
    path = PurePosixPath(value)
    if path.is_absolute() or any(part in {"", ".", ".."} for part in value.split("/")):
        raise PathEscapeError("The path must stay inside its root folder")
    return path.parts


def _list_dir(path: Path) -> list[_Entry]:
    """Read a directory, sorted by name, without following links."""
    entries = []
    with os.scandir(path) as iterator:
        for entry in iterator:
            if entry.name.startswith("."):
                continue
            info = entry.stat(follow_symlinks=False)
            entries.append(
                _Entry(
                    name=entry.name,
                    is_dir=stat.S_ISDIR(info.st_mode),
                    is_file=stat.S_ISREG(info.st_mode),
                    size=info.st_size,
                    mtime_ns=info.st_mtime_ns,
                )
            )
    return sorted(entries, key=lambda item: item.name)


def _object_info(external_id: str, size: int, mtime_ns: int) -> ObjectInfo:
    """Describe a file; the version changes when its size or modification time changes."""
    return ObjectInfo(
        external_id=external_id,
        name=PurePosixPath(external_id).name,
        size=size,
        version=f"{mtime_ns}-{size}",
        modified_at=datetime.fromtimestamp(mtime_ns / 1e9, UTC),
    )


class LocalFolderReader:
    """Read-only access to media files under one canonical folder; links are never followed."""

    capabilities = Capabilities(list=True, read=True, write=False)

    def __init__(self, root: Path) -> None:
        self._root = root

    @classmethod
    def under(cls, base: str, subpath: str = "") -> "LocalFolderReader":
        """Open a folder inside a configured base folder and refuse paths that leave it."""
        try:
            base_path = Path(base).resolve(strict=True)
            root = base_path.joinpath(*relative_parts(subpath)) if subpath else base_path
            resolved = root.resolve(strict=True)
        except FileNotFoundError as exc:
            raise InvalidInputError("The folder does not exist", code="folder_not_found") from exc
        if not resolved.is_relative_to(base_path):
            raise PathEscapeError("The folder must stay inside its root folder")
        if not resolved.is_dir():
            raise InvalidInputError("The path is not a folder", code="folder_not_found")
        return cls(resolved)

    async def check(self) -> None:
        """Verify that the folder can be listed."""
        if not await asyncio.to_thread(os.access, self._root, os.R_OK | os.X_OK):
            raise StorageUnavailableError("The folder cannot be read")

    async def iter_objects(self, start_after: str | None = None) -> AsyncIterator[ObjectInfo]:
        """Yield media files depth first in path order, skipping links and hidden names."""
        after = relative_parts(start_after) if start_after else ()
        async for info in self._iter_dir((), after):
            yield info

    async def _iter_dir(
        self, parts: tuple[str, ...], after: tuple[str, ...]
    ) -> AsyncIterator[ObjectInfo]:
        """Yield the media files of one directory tree in path order."""
        if after and parts < after[: len(parts)]:
            return
        try:
            entries = await asyncio.to_thread(_list_dir, self._root.joinpath(*parts))
        except OSError:
            return
        for entry in entries:
            child = (*parts, entry.name)
            if entry.is_dir:
                async for info in self._iter_dir(child, after):
                    yield info
            elif entry.is_file and child > after and media_type_for(entry.name):
                yield _object_info("/".join(child), entry.size, entry.mtime_ns)

    async def stat(self, external_id: str) -> ObjectInfo:
        """Return the current size and version of one file."""
        fd = await asyncio.to_thread(self._open, external_id)
        try:
            info = os.fstat(fd)
        finally:
            os.close(fd)
        return _object_info(external_id, info.st_size, info.st_mtime_ns)

    async def open_stream(
        self, external_id: str, byte_range: ByteRange | None = None
    ) -> AsyncIterator[bytes]:
        """Stream a file or a range of it."""
        fd = await asyncio.to_thread(self._open, external_id)
        try:
            start = byte_range.start if byte_range else 0
            remaining = (
                byte_range.end - start + 1 if byte_range and byte_range.end is not None else None
            )
            position = start
            while remaining is None or remaining > 0:
                size = (
                    STREAM_CHUNK_BYTES if remaining is None else min(remaining, STREAM_CHUNK_BYTES)
                )
                chunk = await asyncio.to_thread(os.pread, fd, size, position)
                if not chunk:
                    break
                position += len(chunk)
                if remaining is not None:
                    remaining -= len(chunk)
                yield chunk
        finally:
            os.close(fd)

    def _open(self, external_id: str) -> int:
        """Open a regular file without following links and confirm where it really is."""
        path = self._root.joinpath(*relative_parts(external_id))
        try:
            fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | getattr(os, "O_CLOEXEC", 0))
        except OSError as exc:
            raise ObjectNotFoundError("File not found") from exc
        try:
            real = Path(f"/proc/self/fd/{fd}").readlink()
            if not real.is_relative_to(self._root) or not stat.S_ISREG(os.fstat(fd).st_mode):
                raise ObjectNotFoundError("File not found")
        except BaseException:
            os.close(fd)
            raise
        return fd
