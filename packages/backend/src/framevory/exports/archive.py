import math
import re
import zipfile
from collections.abc import AsyncIterable
from datetime import datetime
from types import TracebackType
from typing import IO, Self

from framevory.storage.s3 import S3Bucket, UploadedPart

MIN_PART_BYTES = 16 * 1024 * 1024
MAX_PARTS = 9_000  # S3 allows 10,000; the rest absorbs a wrong size estimate
ZIP_EPOCH = datetime(1980, 1, 1)
ARCHIVE_TYPE = "application/zip"
_UNSAFE_NAME = re.compile(r"[\x00-\x1f\x7f/\\]")


def part_size(estimated_bytes: int) -> int:
    """Return a part size in whole MiB that keeps an archive under the S3 part limit."""
    mebibyte = 1024 * 1024
    return max(MIN_PART_BYTES, math.ceil(estimated_bytes / MAX_PARTS / mebibyte) * mebibyte)


def safe_name(name: str) -> str:
    """Return a file name without folders or control characters for a ZIP entry."""
    cleaned = _UNSAFE_NAME.sub("_", name).strip().lstrip(".")
    return cleaned[:200] or "file"


class _Sink:
    """A write-only file without seek, so the ZIP writer adds data descriptors."""

    def __init__(self) -> None:
        self.buffer = bytearray()

    def write(self, data: bytes) -> int:
        """Collect bytes until the archive sends them as a part."""
        self.buffer += data
        return len(data)

    def flush(self) -> None:
        """Keep the bytes; the archive sends them."""

    def close(self) -> None:
        """Keep the bytes; the archive sends them."""


class ZipUpload:
    """A ZIP archive (ZIP64, data descriptors) written to a multipart upload part by part."""

    def __init__(self, bucket: S3Bucket, key: str, part_bytes: int) -> None:
        self._bucket = bucket
        self._key = key
        self._part_bytes = part_bytes
        self._sink = _Sink()
        self._zip = zipfile.ZipFile(self._sink, "w", allowZip64=True)
        self._upload_id: str | None = None
        self._parts: list[UploadedPart] = []
        self.size = 0

    async def __aenter__(self) -> Self:
        self._upload_id = await self._bucket.create_multipart(self._key, ARCHIVE_TYPE)
        return self

    async def __aexit__(
        self,
        kind: type[BaseException] | None,
        error: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        if self._upload_id is None:
            return
        try:
            if error is None:
                self._zip.close()
                await self._send(final=True)
                await self._bucket.complete_multipart(self._key, self._upload_id, self._parts)
                return
        except BaseException:
            await self._bucket.abort_multipart(self._key, self._upload_id)
            raise
        await self._bucket.abort_multipart(self._key, self._upload_id)

    async def add(
        self,
        name: str,
        chunks: AsyncIterable[bytes],
        modified: datetime | None = None,
        *,
        compress: bool = False,
    ) -> None:
        """Add one entry from a stream of bytes."""
        entry = zipfile.ZipInfo(name, date_time=_zip_time(modified))
        entry.compress_type = zipfile.ZIP_DEFLATED if compress else zipfile.ZIP_STORED
        member: IO[bytes] = self._zip.open(entry, "w", force_zip64=True)
        try:
            async for chunk in chunks:
                member.write(chunk)
                await self._send()
        finally:
            member.close()
        await self._send()

    async def _send(self, *, final: bool = False) -> None:
        """Upload every full part, and the rest at the end."""
        if self._upload_id is None:
            raise RuntimeError("The upload has not started")
        buffer = self._sink.buffer
        while len(buffer) >= self._part_bytes or (final and buffer):
            data = bytes(buffer[: self._part_bytes])
            del buffer[: self._part_bytes]
            number = len(self._parts) + 1
            etag = await self._bucket.upload_part(self._key, self._upload_id, number, data)
            self._parts.append(UploadedPart(number, etag))
            self.size += len(data)


def _zip_time(moment: datetime | None) -> tuple[int, int, int, int, int, int]:
    """Return a ZIP time stamp; ZIP cannot store times before 1980."""
    value = moment.replace(tzinfo=None) if moment is not None else ZIP_EPOCH
    value = max(value, ZIP_EPOCH)
    return (value.year, value.month, value.day, value.hour, value.minute, value.second)
