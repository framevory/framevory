from collections.abc import AsyncIterator, Sequence

import pytest

from framevory.storage.ports import StorageUnavailableError
from framevory.storage.s3 import S3Bucket, UploadedPart


class RecordingBucket(S3Bucket):
    """Keep the requests of a stream instead of sending them."""

    def __init__(self, fail_part: int | None = None) -> None:
        self.objects: dict[str, bytes] = {}
        self.parts: list[bytes] = []
        self.aborted = False
        self._fail_part = fail_part

    async def put(self, key: str, data: bytes, content_type: str) -> None:
        """Keep a small object."""
        self.objects[key] = data

    async def create_multipart(self, key: str, content_type: str) -> str:
        """Start a multipart upload."""
        return "upload-1"

    async def upload_part(self, key: str, upload_id: str, number: int, data: bytes) -> str:
        """Keep one part, or fail."""
        if number == self._fail_part:
            raise StorageUnavailableError("The part cannot be stored")
        self.parts.append(data)
        return str(number)

    async def complete_multipart(
        self, key: str, upload_id: str, parts: Sequence[UploadedPart]
    ) -> None:
        """Join the parts."""
        assert [part.number for part in parts] == list(range(1, len(self.parts) + 1))
        self.objects[key] = b"".join(self.parts)

    async def abort_multipart(self, key: str, upload_id: str) -> None:
        """Remember that the upload was aborted."""
        self.aborted = True


async def _chunks(*chunks: bytes) -> AsyncIterator[bytes]:
    """Yield the chunks."""
    for chunk in chunks:
        yield chunk


@pytest.mark.parametrize(
    ("chunks", "parts"),
    [
        ((), []),
        ((b"abcd",), []),
        ((b"abc", b"de"), [b"abcd", b"e"]),
        ((b"abcdefgh",), [b"abcd", b"efgh"]),
        ((b"abcdefghi",), [b"abcd", b"efgh", b"i"]),
    ],
)
async def test_a_long_stream_is_stored_in_parts(
    chunks: tuple[bytes, ...], parts: list[bytes]
) -> None:
    """A stream up to one part is one request; a longer one has full parts and a last part."""
    bucket = RecordingBucket()
    await bucket.put_stream("key", _chunks(*chunks), "image/jpeg", part_bytes=4)
    assert bucket.objects == {"key": b"".join(chunks)}
    assert bucket.parts == parts


async def test_a_failed_stream_is_aborted() -> None:
    """The stored parts do not stay when a part fails."""
    bucket = RecordingBucket(fail_part=2)
    with pytest.raises(StorageUnavailableError):
        await bucket.put_stream("key", _chunks(b"abcdefghi"), "image/jpeg", part_bytes=4)
    assert bucket.aborted
    assert bucket.objects == {}
