from collections.abc import AsyncIterator

from framevory.common.errors import InvalidInputError, NotFoundError
from framevory.connectors.base import CloudDrive, CloudFolder
from framevory.connectors.http import FolderNotFoundError
from framevory.storage.ports import ByteRange, Capabilities, ObjectInfo, ObjectNotFoundError


class CloudSourceReader:
    """File access to a cloud source; listing happens in the sync, through change cursors."""

    capabilities = Capabilities(list=False)

    def __init__(self, drive: CloudDrive, root: CloudFolder) -> None:
        self._drive = drive
        self._root = root

    async def check(self) -> None:
        """Verify that the account can still read the source folder."""
        try:
            folder = await self._drive.item(self._root.id)
        except NotFoundError as exc:
            raise FolderNotFoundError from exc
        if folder.removed or not folder.is_folder:
            raise FolderNotFoundError

    def iter_objects(self, start_after: str | None = None) -> AsyncIterator[ObjectInfo]:
        """Refuse ordered listing, which cloud sources do not offer."""
        raise InvalidInputError("Cloud sources are listed by their sync", code="not_supported")

    async def stat(self, external_id: str) -> ObjectInfo:
        """Return the current information of one file."""
        item = await self._drive.item(external_id)
        if item.removed or item.is_folder:
            raise ObjectNotFoundError("The file is not available")
        return ObjectInfo(
            external_id=item.id,
            name=item.name,
            size=item.size,
            version=item.version,
            modified_at=item.modified_at,
        )

    def open_stream(
        self, external_id: str, byte_range: ByteRange | None = None
    ) -> AsyncIterator[bytes]:
        """Stream the bytes of one file, or of a range of it."""
        return self._drive.download(external_id, byte_range)
