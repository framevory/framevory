import re
from collections.abc import AsyncIterator
from datetime import datetime
from typing import Any
from urllib.parse import parse_qs, urlsplit

from framevory.common.errors import NotFoundError
from framevory.connectors.base import ChangePage, CloudFolder, CloudItem
from framevory.connectors.http import (
    AuthorizedApi,
    CursorExpiredError,
    FolderNotFoundError,
    Params,
    ProviderRefusedError,
    json_body,
    range_header,
    ranged_body,
)
from framevory.storage.ports import ByteRange, ObjectNotFoundError, StorageUnavailableError

SCOPES = ("https://www.googleapis.com/auth/drive.readonly",)
AUTHORIZE_PARAMS = (("access_type", "offline"), ("prompt", "consent"))
FOLDER_TYPE = "application/vnd.google-apps.folder"
NATIVE_PREFIX = "application/vnd.google-apps."
FILE_FIELDS = "id,name,mimeType,parents,trashed,size,modifiedTime,md5Checksum,headRevisionId"
PERMISSION_FIELDS = "nextPageToken,permissions(type,emailAddress,domain,allowFileDiscovery)"
CHANGE_FIELDS = f"nextPageToken,newStartPageToken,changes(fileId,removed,file({FILE_FIELDS}))"
PAGE_SIZE = 1000
PERMISSION_PAGE_SIZE = 100
CURSOR_EXPIRED = frozenset({400, 404, 410})
PERMISSION_DENIED = frozenset({403, 404})
_ID = re.compile(r"^[A-Za-z0-9_-]{1,200}$")
_FOLDER_PATH = re.compile(r"/folders/([A-Za-z0-9_-]{1,200})")


def folder_id_from_url(url: str) -> str:
    """Read the folder id from a Drive folder link, or accept a bare folder id."""
    value = url.strip()
    if _ID.match(value):
        return value
    parts = urlsplit(value)
    if parts.scheme == "https" and parts.hostname == "drive.google.com":
        match = _FOLDER_PATH.search(parts.path)
        if match:
            return match.group(1)
        ids = parse_qs(parts.query).get("id", [])
        if ids and _ID.match(ids[0]):
            return ids[0]
    raise FolderNotFoundError("Use the link of a Google Drive folder")


class GoogleDrive:
    """Google Drive API v3 access to one account; shared drive folders are supported."""

    def __init__(self, api: AuthorizedApi, base_url: str, root: CloudFolder | None = None) -> None:
        self._api = api
        self._base = base_url.rstrip("/")
        self._root = root

    async def account(self) -> str:
        """Return the email address of the connected account."""
        document = await self._api.get_json(f"{self._base}/about", {"fields": "user(emailAddress)"})
        user = document.get("user")
        email = user.get("emailAddress") if isinstance(user, dict) else None
        if not isinstance(email, str) or "@" not in email:
            raise ProviderRefusedError("The provider did not report the account")
        return email.lower()

    async def resolve_folder(self, url: str) -> CloudFolder:
        """Find the folder a link points to; files and unreadable folders are refused."""
        folder_id = folder_id_from_url(url)
        try:
            document = await self._api.get_json(
                f"{self._base}/files/{folder_id}",
                {"fields": "id,name,mimeType,driveId,trashed", "supportsAllDrives": "true"},
            )
        except NotFoundError as exc:
            raise FolderNotFoundError from exc
        if document.get("mimeType") != FOLDER_TYPE or document.get("trashed"):
            raise FolderNotFoundError("The link does not point to a folder")
        drive_id = document.get("driveId")
        return CloudFolder(
            id=str(document["id"]),
            name=str(document.get("name", "")),
            drive_id=drive_id if isinstance(drive_id, str) else None,
        )

    async def start_cursor(self) -> str:
        """Return the page token of the current moment."""
        document = await self._api.get_json(
            f"{self._base}/changes/startPageToken", self._drive_params()
        )
        token = document.get("startPageToken")
        if not isinstance(token, str) or not token:
            raise StorageUnavailableError("The provider returned no change token")
        return token

    async def change_page(self, cursor: str) -> ChangePage:
        """Return one page of changes; a refused page token needs a full scan."""
        params: dict[str, str | int] = {
            "pageToken": cursor,
            "pageSize": PAGE_SIZE,
            "includeRemoved": "true",
            "fields": CHANGE_FIELDS,
            **self._drive_params(),
        }
        response = await self._api.get(f"{self._base}/changes", params)
        if response.status_code in CURSOR_EXPIRED:
            raise CursorExpiredError
        document = json_body(response)
        items = [
            self._change(change)
            for change in document.get("changes", [])
            if isinstance(change, dict) and isinstance(change.get("fileId"), str)
        ]
        following = document.get("nextPageToken")
        if isinstance(following, str) and following:
            return ChangePage(items, following, done=False)
        latest = document.get("newStartPageToken")
        if not isinstance(latest, str) or not latest:
            raise StorageUnavailableError("The provider returned no change token")
        return ChangePage(items, latest, done=True)

    async def children(self, folder_id: str) -> AsyncIterator[CloudItem]:
        """Yield the readable files and folders directly inside a folder."""
        params: dict[str, str | int] = {
            "q": f"'{_checked(folder_id)}' in parents and trashed = false",
            "fields": f"nextPageToken,files({FILE_FIELDS})",
            "pageSize": PAGE_SIZE,
            "supportsAllDrives": "true",
        }
        if self._root is not None and self._root.drive_id:
            params |= {
                "corpora": "drive",
                "driveId": self._root.drive_id,
                "includeItemsFromAllDrives": "true",
            }
        token: str | None = None
        while True:
            page = await self._api.get_json(
                f"{self._base}/files", {**params, **({"pageToken": token} if token else {})}
            )
            for document in page.get("files", []):
                if isinstance(document, dict):
                    item = _item(document)
                    if not item.removed:
                        yield item
            token = page.get("nextPageToken")
            if not isinstance(token, str) or not token:
                return

    async def principals(self, item_id: str) -> list[str]:
        """Return the users, groups, discoverable domains and public access of a file."""
        found: set[str] = set()
        token: str | None = None
        while True:
            params: Params = {
                "fields": PERMISSION_FIELDS,
                "pageSize": PERMISSION_PAGE_SIZE,
                "supportsAllDrives": "true",
                **({"pageToken": token} if token else {}),
            }
            response = await self._api.get(
                f"{self._base}/files/{_checked(item_id)}/permissions", params
            )
            if response.status_code in PERMISSION_DENIED:
                return sorted(found)
            document = json_body(response)
            for permission in document.get("permissions", []):
                principal = _principal(permission) if isinstance(permission, dict) else None
                if principal is not None:
                    found.add(principal)
            token = document.get("nextPageToken")
            if not isinstance(token, str) or not token:
                return sorted(found)

    async def item(self, item_id: str) -> CloudItem:
        """Return the current state of one item."""
        document = await self._api.get_json(
            f"{self._base}/files/{_checked(item_id)}",
            {"fields": FILE_FIELDS, "supportsAllDrives": "true"},
        )
        return _item(document)

    async def download(self, item_id: str, byte_range: ByteRange | None) -> AsyncIterator[bytes]:
        """Stream the content of a stored file."""
        async with self._api.stream(
            f"{self._base}/files/{_checked(item_id)}",
            {"alt": "media", "supportsAllDrives": "true"},
            range_header(byte_range),
        ) as response:
            async for chunk in ranged_body(response, byte_range):
                yield chunk

    def _drive_params(self) -> dict[str, str]:
        """Scope change requests to the shared drive of the folder, if any."""
        if self._root is not None and self._root.drive_id:
            return {
                "supportsAllDrives": "true",
                "includeItemsFromAllDrives": "true",
                "driveId": self._root.drive_id,
            }
        return {"supportsAllDrives": "true"}

    @staticmethod
    def _change(change: dict[str, Any]) -> CloudItem:
        """Turn a change into an item; removed and inaccessible files carry only their id."""
        document = change.get("file")
        if change.get("removed") or not isinstance(document, dict):
            return CloudItem(id=str(change["fileId"]), removed=True)
        return _item(document)


def _item(document: dict[str, Any]) -> CloudItem:
    """Read a file resource; trashed files and Google documents count as removed."""
    mime_type = str(document.get("mimeType", ""))
    folder = mime_type == FOLDER_TYPE
    native = mime_type.startswith(NATIVE_PREFIX) and not folder
    parents = document.get("parents") or []
    modified = document.get("modifiedTime")
    version = document.get("headRevisionId") or document.get("md5Checksum") or modified or ""
    return CloudItem(
        id=str(document.get("id", "")),
        name=str(document.get("name", "")),
        parent_id=str(parents[0]) if parents else None,
        is_folder=folder,
        size=int(document.get("size") or 0),
        version=str(version),
        modified_at=_time(modified),
        removed=bool(document.get("trashed")) or native,
    )


def _principal(permission: dict[str, Any]) -> str | None:
    """Map a permission; domain and public access count only when discoverable."""
    kind = permission.get("type")
    email = str(permission.get("emailAddress") or "").lower()
    domain = str(permission.get("domain") or "").lower()
    discoverable = permission.get("allowFileDiscovery") is True
    if kind == "user" and email:
        return f"email:{email}"
    if kind == "group" and email:
        return f"group:google_drive:{email}"
    if kind == "domain" and domain and discoverable:
        return f"domain:{domain}"
    if kind == "anyone" and discoverable:
        return "anyone"
    return None


def _checked(item_id: str) -> str:
    """Refuse ids that could change the request path."""
    if not _ID.match(item_id):
        raise ObjectNotFoundError("The item id is not valid")
    return item_id


def _time(value: object) -> datetime | None:
    """Parse an RFC 3339 time."""
    if not isinstance(value, str):
        return None
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        return None
