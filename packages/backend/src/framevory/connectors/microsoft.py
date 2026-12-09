import base64
import re
from collections.abc import AsyncIterator
from datetime import datetime
from typing import Any
from urllib.parse import urlsplit

import httpx

from framevory.common.egress import check_endpoint
from framevory.common.errors import NotFoundError
from framevory.connectors.base import ChangePage, CloudFolder, CloudItem
from framevory.connectors.http import (
    AuthorizedApi,
    CursorExpiredError,
    FolderNotFoundError,
    ProviderRefusedError,
    json_body,
    range_header,
    ranged_body,
)
from framevory.storage.ports import ByteRange, ObjectNotFoundError, StorageUnavailableError

SCOPES = ("offline_access", "User.Read", "User.ReadBasic.All", "Files.Read.All", "Sites.Read.All")
ITEM_SELECT = "id,name,size,cTag,eTag,lastModifiedDateTime,parentReference,file,folder,root,deleted"
PAGE_SIZE = 200
PERMISSION_DENIED = frozenset({403, 404})
_ID = re.compile(r"^[A-Za-z0-9!._-]{1,255}$")
_USER_ID = re.compile(r"^[0-9A-Fa-f-]{36}$")


def share_token(url: str) -> str:
    """Encode a sharing link for the shares API: u! and unpadded base64url."""
    value = url.strip()
    parts = urlsplit(value)
    if parts.scheme != "https" or not parts.hostname:
        raise FolderNotFoundError("Use the link of a OneDrive or SharePoint folder")
    return "u!" + base64.urlsafe_b64encode(value.encode("utf-8")).decode("ascii").rstrip("=")


class GraphDrive:
    """Microsoft Graph access to one OneDrive or SharePoint document library."""

    def __init__(
        self,
        api: AuthorizedApi,
        base_url: str,
        root: CloudFolder | None = None,
        *,
        allow_insecure: bool = False,
    ) -> None:
        self._api = api
        self._base = base_url.rstrip("/")
        self._root = root
        self._allow_insecure = allow_insecure
        self._emails: dict[str, str | None] = {}

    async def account(self) -> str:
        """Return the email address of the connected account."""
        document = await self._api.get_json(
            f"{self._base}/me", {"$select": "mail,userPrincipalName"}
        )
        email = document.get("mail") or document.get("userPrincipalName")
        if not isinstance(email, str) or "@" not in email:
            raise ProviderRefusedError("The provider did not report the account")
        return email.lower()

    async def resolve_folder(self, url: str) -> CloudFolder:
        """Find the folder a sharing link points to."""
        try:
            document = await self._api.get_json(
                f"{self._base}/shares/{share_token(url)}/driveItem",
                {"$select": "id,name,folder,root,parentReference"},
            )
        except NotFoundError as exc:
            raise FolderNotFoundError from exc
        parent = document.get("parentReference")
        drive_id = parent.get("driveId") if isinstance(parent, dict) else None
        if ("folder" not in document and "root" not in document) or not isinstance(drive_id, str):
            raise FolderNotFoundError("The link does not point to a folder")
        return CloudFolder(
            id=_checked(str(document.get("id", ""))),
            name=str(document.get("name", "")),
            drive_id=_checked(drive_id),
        )

    async def start_cursor(self) -> str:
        """Return the delta link of the current moment."""
        document = await self._api.get_json(
            f"{self._drive_url()}/root/delta", {"token": "latest", "$select": ITEM_SELECT}
        )
        link = document.get("@odata.deltaLink")
        if not isinstance(link, str):
            raise StorageUnavailableError("The provider returned no delta link")
        return self._own(link)

    async def change_page(self, cursor: str) -> ChangePage:
        """Return one page of drive changes; 410 Gone needs a full scan."""
        response = await self._api.get(self._own(cursor))
        if response.status_code == httpx.codes.GONE:
            raise CursorExpiredError
        document = json_body(response)
        items = [_item(value) for value in document.get("value", []) if isinstance(value, dict)]
        following = document.get("@odata.nextLink")
        if isinstance(following, str):
            return ChangePage(items, self._own(following), done=False)
        latest = document.get("@odata.deltaLink")
        if not isinstance(latest, str):
            raise StorageUnavailableError("The provider returned no delta link")
        return ChangePage(items, self._own(latest), done=True)

    async def children(self, folder_id: str) -> AsyncIterator[CloudItem]:
        """Yield the files and folders directly inside a folder."""
        url: str | None = f"{self._drive_url()}/items/{_checked(folder_id)}/children"
        params: dict[str, str | int] | None = {"$select": ITEM_SELECT, "$top": PAGE_SIZE}
        while url is not None:
            document = await self._api.get_json(url, params)
            params = None
            for value in document.get("value", []):
                if isinstance(value, dict):
                    item = _item(value)
                    if not item.removed:
                        yield item
            following = document.get("@odata.nextLink")
            url = self._own(following) if isinstance(following, str) else None

    async def principals(self, item_id: str) -> list[str]:
        """Return the users and groups granted access; sharing links grant nothing here."""
        found: set[str] = set()
        url: str | None = f"{self._drive_url()}/items/{_checked(item_id)}/permissions"
        while url is not None:
            response = await self._api.get(url)
            if response.status_code in PERMISSION_DENIED:
                return sorted(found)
            document = json_body(response)
            for permission in document.get("value", []):
                if isinstance(permission, dict):
                    found |= await self._granted(permission)
            following = document.get("@odata.nextLink")
            url = self._own(following) if isinstance(following, str) else None
        return sorted(found)

    async def item(self, item_id: str) -> CloudItem:
        """Return the current state of one item."""
        document = await self._api.get_json(
            f"{self._drive_url()}/items/{_checked(item_id)}", {"$select": ITEM_SELECT}
        )
        return _item(document)

    async def download(self, item_id: str, byte_range: ByteRange | None) -> AsyncIterator[bytes]:
        """Follow the download redirect to its pre-authenticated address without the token."""
        url = f"{self._drive_url()}/items/{_checked(item_id)}/content"
        async with self._api.stream(url, headers=range_header(byte_range)) as response:
            if not response.is_redirect:
                async for chunk in ranged_body(response, byte_range):
                    yield chunk
                return
            location = response.headers.get("Location", "")
        await self._check_download(location)
        async with self._api.stream_unauthorized(location, range_header(byte_range)) as download:
            async for chunk in ranged_body(download, byte_range):
                yield chunk

    async def _check_download(self, location: str) -> None:
        """Allow only public HTTPS download addresses, unless insecure development is on."""
        if urlsplit(location).scheme != "https" and not self._allow_insecure:
            raise ProviderRefusedError("The download address is not HTTPS")
        await check_endpoint(location, allow_private=self._allow_insecure)

    async def _granted(self, permission: dict[str, Any]) -> set[str]:
        """Map the user and group of a direct permission."""
        if "link" in permission:
            return set()
        identities = permission.get("grantedToV2") or permission.get("grantedTo") or {}
        if not isinstance(identities, dict):
            return set()
        found: set[str] = set()
        group = identities.get("group") or identities.get("siteGroup")
        if isinstance(group, dict) and group.get("id"):
            found.add(f"group:microsoft:{str(group['id']).lower()}")
        user = identities.get("user")
        if isinstance(user, dict):
            email = await self._user_email(user)
            if email is not None:
                found.add(f"email:{email}")
        return found

    async def _user_email(self, user: dict[str, Any]) -> str | None:
        """Return the mail address of a user identity, looked up once per user id."""
        email = user.get("email")
        if isinstance(email, str) and "@" in email:
            return email.lower()
        user_id = user.get("id")
        if not isinstance(user_id, str) or not _USER_ID.match(user_id):
            return None
        if user_id not in self._emails:
            response = await self._api.get(f"{self._base}/users/{user_id}", {"$select": "mail"})
            mail = None
            if response.status_code not in PERMISSION_DENIED:
                mail = json_body(response).get("mail")
            self._emails[user_id] = mail.lower() if isinstance(mail, str) and "@" in mail else None
        return self._emails[user_id]

    def _drive_url(self) -> str:
        """Return the address of the source's drive."""
        if self._root is None or not self._root.drive_id:
            raise ProviderRefusedError("The source has no drive")
        return f"{self._base}/drives/{_checked(self._root.drive_id)}"

    def _own(self, link: str) -> str:
        """Accept only paging links that point back at the configured Graph address."""
        if not link.startswith(f"{self._base}/"):
            raise ProviderRefusedError("The provider returned a foreign link")
        return link


def _item(document: dict[str, Any]) -> CloudItem:
    """Read a drive item; deleted items and items that are neither file nor folder are removed."""
    folder = "folder" in document or "root" in document
    removed = "deleted" in document or (not folder and "file" not in document)
    parent = document.get("parentReference")
    parent_id = parent.get("id") if isinstance(parent, dict) else None
    version = document.get("cTag") or document.get("eTag") or ""
    return CloudItem(
        id=str(document.get("id", "")),
        name=str(document.get("name", "")),
        parent_id=parent_id if isinstance(parent_id, str) else None,
        is_folder=folder,
        size=int(document.get("size") or 0),
        version=str(version),
        modified_at=_time(document.get("lastModifiedDateTime")),
        removed=removed,
    )


def _checked(item_id: str) -> str:
    """Refuse ids that could change the request path."""
    if not _ID.match(item_id):
        raise ObjectNotFoundError("The item id is not valid")
    return item_id


def _time(value: object) -> datetime | None:
    """Parse an ISO 8601 time."""
    if not isinstance(value, str):
        return None
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        return None
