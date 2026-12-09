from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

from framevory.storage.ports import ByteRange


@dataclass(frozen=True)
class CloudFolder:
    """The folder a cloud source reads; drive_id is set for shared drives and Graph."""

    id: str
    name: str
    drive_id: str | None = None


@dataclass(frozen=True)
class CloudItem:
    """A file or folder as the provider reports it; removed covers deleted and trashed."""

    id: str
    name: str = ""
    parent_id: str | None = None
    is_folder: bool = False
    size: int = 0
    version: str = ""
    modified_at: datetime | None = None
    removed: bool = False


@dataclass(frozen=True)
class ChangePage:
    """One page of changes and the cursor to continue from; done marks the last page."""

    items: list[CloudItem]
    cursor: str
    done: bool


class CloudDrive(Protocol):
    """Read-only access to one connected account's drive."""

    async def account(self) -> str:
        """Return the email address of the connected account."""
        ...

    async def resolve_folder(self, url: str) -> CloudFolder:
        """Find the folder a link points to."""
        ...

    async def start_cursor(self) -> str:
        """Return a change cursor for the current moment."""
        ...

    async def change_page(self, cursor: str) -> ChangePage:
        """Return the changes after a cursor."""
        ...

    def children(self, folder_id: str) -> AsyncIterator[CloudItem]:
        """Yield the files and folders directly inside a folder."""
        ...

    async def principals(self, item_id: str) -> list[str]:
        """Return who may read an item upstream, as principals."""
        ...

    async def item(self, item_id: str) -> CloudItem:
        """Return the current state of one item."""
        ...

    def download(self, item_id: str, byte_range: ByteRange | None) -> AsyncIterator[bytes]:
        """Stream the content of a file, or of a range of it."""
        ...
