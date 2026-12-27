import io
import zipfile
from collections.abc import AsyncIterator, Sequence
from datetime import datetime
from typing import cast

import pytest

from framevory.common.zip import safe_name
from framevory.exports.archive import MIN_PART_BYTES, ZipUpload, part_size
from framevory.storage.s3 import S3Bucket, UploadedPart

PART_BYTES = 1024


class FakeBucket:
    """A bucket that keeps one multipart upload in memory."""

    def __init__(self) -> None:
        self.parts: dict[int, bytes] = {}
        self.completed: bytes | None = None
        self.aborted = False

    async def create_multipart(self, key: str, content_type: str) -> str:
        """Start the upload."""
        return "upload-1"

    async def upload_part(self, key: str, upload_id: str, number: int, data: bytes) -> str:
        """Keep one part."""
        self.parts[number] = data
        return f"etag-{number}"

    async def complete_multipart(
        self, key: str, upload_id: str, parts: Sequence[UploadedPart]
    ) -> None:
        """Join the parts in their order."""
        self.completed = b"".join(self.parts[part.number] for part in parts)

    async def abort_multipart(self, key: str, upload_id: str) -> None:
        """Drop the parts."""
        self.aborted = True


async def _stream(data: bytes, chunk: int = 300) -> AsyncIterator[bytes]:
    """Yield data in small chunks."""
    for start in range(0, len(data), chunk):
        yield data[start : start + chunk]


async def test_archive_is_a_valid_zip_sent_in_parts() -> None:
    """Entries keep their bytes, and every part except the last has the part size."""
    bucket = FakeBucket()
    photo = bytes(range(256)) * 20
    async with ZipUpload(cast("S3Bucket", bucket), "export.zip", PART_BYTES) as archive:
        await archive.add("originals/1/photo.jpg", _stream(photo), datetime(2026, 7, 1, 10, 30))
        await archive.add("old.txt", _stream(b"before 1980"), datetime(1970, 1, 1))
        await archive.add("data.json", _stream(b'{"a": 1}' * 100), compress=True)
    assert bucket.completed is not None
    assert not bucket.aborted
    assert archive.size == len(bucket.completed)
    sizes = [len(bucket.parts[number]) for number in sorted(bucket.parts)]
    assert len(sizes) > 1
    assert set(sizes[:-1]) == {PART_BYTES}
    result = zipfile.ZipFile(io.BytesIO(bucket.completed))
    assert result.testzip() is None
    assert result.read("originals/1/photo.jpg") == photo
    entries = {entry.filename: entry for entry in result.infolist()}
    assert entries["originals/1/photo.jpg"].date_time == (2026, 7, 1, 10, 30, 0)
    assert entries["old.txt"].date_time == (1980, 1, 1, 0, 0, 0)
    assert entries["originals/1/photo.jpg"].compress_type == zipfile.ZIP_STORED
    assert entries["data.json"].compress_type == zipfile.ZIP_DEFLATED


async def test_a_failure_aborts_the_upload() -> None:
    """An error inside the archive frees the parts and stores nothing."""
    bucket = FakeBucket()

    async def broken() -> AsyncIterator[bytes]:
        yield b"x" * 2000
        raise OSError("read failed")

    with pytest.raises(OSError, match="read failed"):
        async with ZipUpload(cast("S3Bucket", bucket), "export.zip", PART_BYTES) as archive:
            await archive.add("file.bin", broken())
    assert bucket.aborted
    assert bucket.completed is None


def test_names_cannot_leave_their_folder() -> None:
    """Separators, control characters and leading dots are replaced or removed."""
    assert safe_name("../../etc/passwd") == "_.._etc_passwd"
    assert safe_name("a\\b\x00c.jpg") == "a_b_c.jpg"
    assert safe_name("...") == "file"
    assert len(safe_name("x" * 500)) == 200


def test_part_size_grows_with_the_archive() -> None:
    """Small archives use the minimum part size; large ones stay under the part limit."""
    assert part_size(0) == MIN_PART_BYTES
    large = part_size(500 * 1024**3)
    assert large > MIN_PART_BYTES
    assert large % (1024 * 1024) == 0
    assert 500 * 1024**3 / large < 10_000
