import math
from collections.abc import AsyncIterable
from datetime import datetime
from types import TracebackType
from typing import Self

from framevory.common.zip import ARCHIVE_TYPE, ZipBuffer
from framevory.storage.s3 import S3Bucket, UploadedPart

MIN_PART_BYTES = 16 * 1024 * 1024
MAX_PARTS = 9_000  # S3 allows 10,000; the rest absorbs a wrong size estimate


def part_size(estimated_bytes: int) -> int:
    """Return a part size in whole MiB that keeps an archive under the S3 part limit."""
    mebibyte = 1024 * 1024
    return max(MIN_PART_BYTES, math.ceil(estimated_bytes / MAX_PARTS / mebibyte) * mebibyte)


class ZipUpload:
    """A ZIP archive written to a multipart upload part by part."""

    def __init__(self, bucket: S3Bucket, key: str, part_bytes: int) -> None:
        self._bucket = bucket
        self._key = key
        self._part_bytes = part_bytes
        self._zip = ZipBuffer()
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
        with self._zip.entry(name, modified, compress=compress) as member:
            async for chunk in chunks:
                member.write(chunk)
                await self._send()
        await self._send()

    async def _send(self, *, final: bool = False) -> None:
        """Upload every full part, and the rest at the end."""
        if self._upload_id is None:
            raise RuntimeError("The upload has not started")
        while len(self._zip) >= self._part_bytes or (final and len(self._zip)):
            data = self._zip.take(self._part_bytes)
            number = len(self._parts) + 1
            etag = await self._bucket.upload_part(self._key, self._upload_id, number, data)
            self._parts.append(UploadedPart(number, etag))
            self.size += len(data)
