import dataclasses
import hashlib
import os
from collections.abc import AsyncIterator, Callable
from contextlib import AbstractAsyncContextManager
from pathlib import Path

import pytest
import pytest_asyncio

from framevory.backup import media
from framevory.backup.media import MediaMirrorError, export_media, import_media, read_manifest
from framevory.config.schema import FramevoryConfig
from framevory.config.secrets import SecretResolver
from framevory.storage.managed import managed_location
from framevory.storage.s3 import S3Bucket, open_bucket

type OpenBucket = Callable[[], AbstractAsyncContextManager[S3Bucket]]


@pytest_asyncio.fixture
async def new_bucket(config: FramevoryConfig, secrets: SecretResolver) -> AsyncIterator[OpenBucket]:
    """Open empty buckets that are emptied again after the test."""
    location = managed_location(config.storage.managed, secrets)
    names: list[str] = []

    def opener() -> AbstractAsyncContextManager[S3Bucket]:
        names.append(f"mirror-{os.urandom(4).hex()}")
        return open_bucket(dataclasses.replace(location, bucket=names[-1]))

    yield opener
    for name in names:
        async with open_bucket(dataclasses.replace(location, bucket=name)) as bucket:
            for key in [key async for key, *_ in bucket.iter_keys()]:
                await bucket.delete(key)


async def contents(bucket: S3Bucket) -> dict[str, bytes]:
    """Return every object of a bucket."""
    found = {}
    async for key, *_ in bucket.iter_keys():
        found[key] = b"".join([chunk async for chunk in bucket.stream(key)])
    return found


async def test_export_copies_only_changes(new_bucket: OpenBucket, tmp_path: Path) -> None:
    """A second export copies changed objects only and removes deleted ones."""
    async with new_bucket() as bucket:
        await bucket.ensure_exists()
        await bucket.put("tenants/a/photo.jpg", b"photo", "image/jpeg")
        await bucket.put("tenants/a/derivatives/1/thumb.jpg", b"thumb", "image/jpeg")

        first = await export_media(bucket, tmp_path)
        again = await export_media(bucket, tmp_path)
        await bucket.put("tenants/a/photo.jpg", b"edited photo", "image/jpeg")
        await bucket.delete("tenants/a/derivatives/1/thumb.jpg")
        changed = await export_media(bucket, tmp_path)

    assert (first.copied, first.kept, first.removed) == (2, 0, 0)
    assert (again.copied, again.kept, again.removed) == (0, 2, 0)
    assert (changed.copied, changed.kept, changed.removed) == (1, 0, 1)
    entries = read_manifest(tmp_path)
    assert list(entries) == ["tenants/a/photo.jpg"]
    assert entries["tenants/a/photo.jpg"].sha256 == hashlib.sha256(b"edited photo").hexdigest()
    assert (tmp_path / "objects/tenants/a/photo.jpg").read_bytes() == b"edited photo"
    assert not (tmp_path / "objects/tenants/a/derivatives").exists()


async def test_import_restores_every_object(
    new_bucket: OpenBucket, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An import uploads small and multipart objects that match the source."""
    monkeypatch.setattr(media, "PART_BYTES", 5 * 1024 * 1024)
    large = os.urandom(11 * 1024 * 1024)
    async with new_bucket() as source:
        await source.ensure_exists()
        await source.put("tenants/a/small.jpg", b"small", "image/jpeg")
        await source.put("tenants/a/large.mov", large, "video/quicktime")
        await export_media(source, tmp_path)
        expected = await contents(source)
    async with new_bucket() as target:
        result = await import_media(target, tmp_path, delete_extra=False)
        again = await import_media(target, tmp_path, delete_extra=False)
        restored = await contents(target)

    assert (result.copied, result.kept) == (2, 0)
    assert (again.copied, again.kept) == (0, 2)
    assert restored == expected


async def test_import_deletes_extra_objects_on_request(
    new_bucket: OpenBucket, tmp_path: Path
) -> None:
    """Objects that the mirror lacks stay unless the import deletes them."""
    async with new_bucket() as bucket:
        await bucket.ensure_exists()
        await bucket.put("kept.jpg", b"kept", "image/jpeg")
        await export_media(bucket, tmp_path)
        await bucket.put("extra.jpg", b"extra", "image/jpeg")

        await import_media(bucket, tmp_path, delete_extra=False)
        assert set(await contents(bucket)) == {"kept.jpg", "extra.jpg"}
        result = await import_media(bucket, tmp_path, delete_extra=True)

        assert result.removed == 1
        assert set(await contents(bucket)) == {"kept.jpg"}


async def test_import_refuses_an_altered_mirror(new_bucket: OpenBucket, tmp_path: Path) -> None:
    """A changed copy stops the import before any upload."""
    async with new_bucket() as source:
        await source.ensure_exists()
        await source.put("a.jpg", b"original", "image/jpeg")
        await export_media(source, tmp_path)
    (tmp_path / "objects/a.jpg").write_bytes(b"tampered")

    async with new_bucket() as target:
        with pytest.raises(MediaMirrorError, match="checksum"):
            await import_media(target, tmp_path, delete_extra=False)
        await target.ensure_exists()
        assert await contents(target) == {}
