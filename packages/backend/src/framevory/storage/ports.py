from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

from framevory.common.errors import NotFoundError, ServiceUnavailableError

STREAM_CHUNK_BYTES = 256 * 1024


class StorageUnavailableError(ServiceUnavailableError):
    """The storage backend cannot be reached or refused the request."""

    code = "storage_unavailable"


class ObjectNotFoundError(NotFoundError):
    """The object does not exist in the source or is outside its root."""


@dataclass(frozen=True)
class ObjectInfo:
    """One file or object as a source reports it."""

    external_id: str
    name: str
    size: int
    version: str
    modified_at: datetime | None


@dataclass(frozen=True)
class ByteRange:
    """Inclusive byte range; end None means to the end of the object."""

    start: int
    end: int | None = None


@dataclass(frozen=True)
class Capabilities:
    """Operations a source supports."""

    list: bool = True
    read: bool = True
    write: bool = False


class SourceReader(Protocol):
    """Read-only access to the files of one source."""

    capabilities: Capabilities

    async def check(self) -> None:
        """Verify that the source is reachable and readable."""
        ...

    def iter_objects(self, start_after: str | None = None) -> AsyncIterator[ObjectInfo]:
        """Yield objects in external id order, after the given id when set."""
        ...

    async def stat(self, external_id: str) -> ObjectInfo:
        """Return the current information of one object."""
        ...

    def open_stream(
        self, external_id: str, byte_range: ByteRange | None = None
    ) -> AsyncIterator[bytes]:
        """Stream the bytes of one object, or of a range of it."""
        ...


async def started(stream: AsyncIterator[bytes]) -> AsyncIterator[bytes]:
    """Read the start of a stream, so that an unreadable object fails now, and return all of it."""
    first = await anext(stream, b"")

    async def whole() -> AsyncIterator[bytes]:
        yield first
        async for chunk in stream:
            yield chunk

    return whole()
