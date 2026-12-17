import base64
import hashlib
import re
import secrets
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import parse_qs, urlparse

import httpx
import respx

GOOGLE_AUTHORIZE = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN = "https://oauth2.googleapis.com/token"
GOOGLE_REVOKE = "https://oauth2.googleapis.com/revoke"
DRIVE = "https://www.googleapis.com/drive/v3"
ENTRA = "https://login.microsoftonline.com/organizations/oauth2/v2.0"
GRAPH = "https://graph.microsoft.com/v1.0"
DOWNLOAD = "https://127.0.0.1/fake-download"
GRAPH_DRIVE = "b!fake-drive"
CLIENT_ID = "framevory-test-client"
CLIENT_SECRET = "fake-cloud-client-secret"
PAGE = 2
FOLDER_TYPE = "application/vnd.google-apps.folder"


@dataclass
class FakeFile:
    """A file or folder of a fake drive with provider-shaped permissions."""

    id: str
    name: str
    parent: str | None
    folder: bool = False
    content: bytes = b""
    revision: int = 1
    trashed: bool = False
    deleted: bool = False
    permissions: list[dict[str, Any]] = field(default_factory=list)
    mime_type: str = "image/jpeg"


@dataclass
class _Code:
    """What the fake provider keeps between consent and token exchange."""

    challenge: str
    redirect_uri: str


@dataclass
class FakeOAuth:
    """Token endpoint with PKCE; rotate gives a new refresh token on every refresh."""

    token_url: str
    rotate: bool = False
    codes: dict[str, _Code] = field(default_factory=dict)
    refresh_tokens: set[str] = field(default_factory=set)
    access_tokens: set[str] = field(default_factory=set)
    revoked: list[str] = field(default_factory=list)

    def consent(self, authorization_url: str) -> tuple[str, str]:
        """Act as the user granting access; return the code and the state."""
        query = _query(authorization_url)
        assert query["client_id"] == CLIENT_ID
        assert query["code_challenge_method"] == "S256"
        code = secrets.token_urlsafe(12)
        self.codes[code] = _Code(query["code_challenge"], query["redirect_uri"])
        return code, query["state"]

    def revoke_all(self) -> None:
        """Invalidate every token, as when the user removes the app's access."""
        self.refresh_tokens.clear()
        self.access_tokens.clear()

    def token(self, request: httpx.Request) -> httpx.Response:
        """Exchange a code or a refresh token after checking the client."""
        form = {key: values[0] for key, values in parse_qs(request.content.decode()).items()}
        if (form.get("client_id"), form.get("client_secret")) != (CLIENT_ID, CLIENT_SECRET):
            return httpx.Response(401, json={"error": "invalid_client"})
        if form.get("grant_type") == "authorization_code":
            pending = self.codes.pop(form.get("code", ""), None)
            if (
                pending is None
                or form.get("redirect_uri") != pending.redirect_uri
                or _challenge(form.get("code_verifier", "")) != pending.challenge
            ):
                return httpx.Response(400, json={"error": "invalid_grant"})
            return self._grant(secrets.token_urlsafe(12))
        refresh_token = form.get("refresh_token", "")
        if refresh_token not in self.refresh_tokens:
            return httpx.Response(400, json={"error": "invalid_grant"})
        if self.rotate:
            self.refresh_tokens.discard(refresh_token)
            return self._grant(secrets.token_urlsafe(12))
        return self._grant(None)

    def revoke(self, request: httpx.Request) -> httpx.Response:
        """Record and invalidate a revoked token."""
        token = parse_qs(request.content.decode()).get("token", [""])[0]
        self.revoked.append(token)
        self.refresh_tokens.discard(token)
        return httpx.Response(200)

    def authorized(self, request: httpx.Request) -> bool:
        """Tell whether a request carries a valid access token."""
        header = request.headers.get("authorization", "")
        return header.startswith("Bearer ") and header[7:] in self.access_tokens

    def _grant(self, refresh_token: str | None) -> httpx.Response:
        """Issue an access token and, when given, a refresh token."""
        access_token = secrets.token_urlsafe(12)
        self.access_tokens.add(access_token)
        body: dict[str, Any] = {"access_token": access_token, "expires_in": 3600}
        if refresh_token is not None:
            self.refresh_tokens.add(refresh_token)
            body["refresh_token"] = refresh_token
        return httpx.Response(200, json=body)


@dataclass
class FakeDrive:
    """Shared state of a fake cloud drive: files, change log and failure switches."""

    account: str
    oauth: FakeOAuth
    files: dict[str, FakeFile] = field(default_factory=dict)
    changes: list[str] = field(default_factory=list)
    expired_before: int = 0
    throttle: int = 0

    def add(self, item: FakeFile) -> FakeFile:
        """Create a file and log the change."""
        self.files[item.id] = item
        self.changes.append(item.id)
        return item

    def change(self, item_id: str, **values: Any) -> None:
        """Change a file and log the change; new content raises the revision."""
        item = self.files[item_id]
        for name, value in values.items():
            setattr(item, name, value)
        if "content" in values:
            item.revision += 1
        self.changes.append(item_id)

    def expire_cursors(self) -> None:
        """Make the provider refuse every cursor issued so far."""
        self.expired_before = len(self.changes) + 1

    def children(self, folder_id: str) -> list[FakeFile]:
        """Return the visible items directly inside a folder."""
        return [
            item
            for item in self.files.values()
            if item.parent == folder_id and not item.trashed and not item.deleted
        ]

    def _throttled(self) -> httpx.Response | None:
        """Answer with 429 while throttling is switched on."""
        if self.throttle <= 0:
            return None
        self.throttle -= 1
        return httpx.Response(429, headers={"Retry-After": "0"})


class FakeGoogleDrive(FakeDrive):
    """Google Drive API v3 served through respx."""

    def __init__(self, account: str) -> None:
        super().__init__(account, FakeOAuth(GOOGLE_TOKEN))

    def install(self, router: respx.MockRouter) -> None:
        """Serve the OAuth and Drive endpoints."""
        router.post(GOOGLE_TOKEN).mock(side_effect=self.oauth.token)
        router.post(GOOGLE_REVOKE).mock(side_effect=self.oauth.revoke)
        router.route(host="www.googleapis.com").mock(side_effect=self._api)

    def _api(self, request: httpx.Request) -> httpx.Response:
        """Dispatch a Drive API request."""
        if request.method != "GET":
            return httpx.Response(405)
        if not self.oauth.authorized(request):
            return httpx.Response(401)
        throttled = self._throttled()
        if throttled is not None:
            return throttled
        path = request.url.path.removeprefix("/drive/v3")
        query = {key: values[0] for key, values in parse_qs(request.url.query.decode()).items()}
        if path == "/about":
            return httpx.Response(200, json={"user": {"emailAddress": self.account}})
        if path == "/changes/startPageToken":
            return httpx.Response(200, json={"startPageToken": str(len(self.changes))})
        if path == "/changes":
            return self._changes(int(query["pageToken"]))
        if path == "/files":
            return self._list(query)
        match = re.fullmatch(r"/files/([^/]+)(/permissions)?", path)
        item = self.files.get(match.group(1)) if match else None
        if match is None or item is None or item.deleted:
            return httpx.Response(404)
        if match.group(2):
            return httpx.Response(200, json={"permissions": item.permissions})
        if query.get("alt") == "media":
            return _content(request, item.content)
        return httpx.Response(200, json=self._file(item))

    def _changes(self, start: int) -> httpx.Response:
        """Return a page of the change log, or refuse an expired token."""
        if start < self.expired_before:
            return httpx.Response(400, json={"error": {"message": "Invalid Value"}})
        page = self.changes[start : start + PAGE]
        entries = []
        for item_id in page:
            item = self.files[item_id]
            if item.deleted:
                entries.append({"fileId": item_id, "removed": True})
            else:
                entries.append({"fileId": item_id, "removed": False, "file": self._file(item)})
        following = start + len(page)
        if following < len(self.changes):
            return httpx.Response(200, json={"changes": entries, "nextPageToken": str(following)})
        return httpx.Response(
            200, json={"changes": entries, "newStartPageToken": str(len(self.changes))}
        )

    def _list(self, query: dict[str, str]) -> httpx.Response:
        """List the children of the folder named in the query, two per page."""
        match = re.fullmatch(r"'([^']+)' in parents and trashed = false", query.get("q", ""))
        if match is None:
            return httpx.Response(400)
        children = self.children(match.group(1))
        offset = int(query.get("pageToken", "0"))
        body: dict[str, Any] = {
            "files": [self._file(item) for item in children[offset : offset + PAGE]]
        }
        if offset + PAGE < len(children):
            body["nextPageToken"] = str(offset + PAGE)
        return httpx.Response(200, json=body)

    @staticmethod
    def _file(item: FakeFile) -> dict[str, Any]:
        """Render a file resource."""
        document: dict[str, Any] = {
            "id": item.id,
            "name": item.name,
            "mimeType": FOLDER_TYPE if item.folder else item.mime_type,
            "parents": [item.parent] if item.parent else [],
            "trashed": item.trashed,
            "modifiedTime": f"2026-11-0{min(item.revision, 9)}T10:00:00.000Z",
        }
        if not item.folder and not item.mime_type.startswith("application/vnd.google-apps"):
            document |= {
                "size": str(len(item.content)),
                "md5Checksum": hashlib.md5(item.content, usedforsecurity=False).hexdigest(),
                "headRevisionId": f"rev-{item.revision}",
            }
        return document


class FakeGraph(FakeDrive):
    """Microsoft Graph served through respx; downloads redirect to a token-free address."""

    def __init__(self, account: str, links: dict[str, str]) -> None:
        super().__init__(account, FakeOAuth(f"{ENTRA}/token", rotate=True))
        self.links = links
        self.mails: dict[str, str] = {}

    def install(self, router: respx.MockRouter) -> None:
        """Serve the OAuth, Graph and download endpoints."""
        router.post(f"{ENTRA}/token").mock(side_effect=self.oauth.token)
        router.route(host="graph.microsoft.com").mock(side_effect=self._api)
        router.route(url__startswith=DOWNLOAD).mock(side_effect=self._download)

    def _api(self, request: httpx.Request) -> httpx.Response:
        """Dispatch a Graph request."""
        if request.method != "GET":
            return httpx.Response(405)
        if not self.oauth.authorized(request):
            return httpx.Response(401)
        throttled = self._throttled()
        if throttled is not None:
            return throttled
        path = request.url.path.removeprefix("/v1.0")
        query = {key: values[0] for key, values in parse_qs(request.url.query.decode()).items()}
        if path == "/me":
            return httpx.Response(200, json={"mail": self.account})
        if match := re.fullmatch(r"/users/([^/]+)", path):
            mail = self.mails.get(match.group(1))
            return httpx.Response(200, json={"mail": mail}) if mail else httpx.Response(404)
        if match := re.fullmatch(r"/shares/u!([^/]+)/driveItem", path):
            url = base64.urlsafe_b64decode(match.group(1) + "=" * (-len(match.group(1)) % 4))
            item = self.files.get(self.links.get(url.decode(), ""))
            return httpx.Response(200, json=self._item(item)) if item else httpx.Response(404)
        prefix = f"/drives/{GRAPH_DRIVE}"
        if path == f"{prefix}/root/delta":
            return self._delta(query.get("token", "latest"))
        match = re.fullmatch(
            rf"{re.escape(prefix)}/items/([^/]+)(/children|/permissions|/content)?", path
        )
        item = self.files.get(match.group(1)) if match else None
        if match is None or item is None or item.deleted or item.trashed:
            return httpx.Response(404)
        part = match.group(2)
        if part == "/children":
            return self._children(item, int(query.get("$skiptoken", "0")))
        if part == "/permissions":
            return httpx.Response(200, json={"value": item.permissions})
        if part == "/content":
            return httpx.Response(302, headers={"Location": f"{DOWNLOAD}/{item.id}"})
        return httpx.Response(200, json=self._item(item))

    def _delta(self, token: str) -> httpx.Response:
        """Return a delta page; latest gives only the link, expired tokens get 410."""
        base = f"{GRAPH}/drives/{GRAPH_DRIVE}/root/delta"
        if token == "latest":
            return httpx.Response(
                200, json={"value": [], "@odata.deltaLink": f"{base}?token={len(self.changes)}"}
            )
        start = int(token)
        if start < self.expired_before:
            return httpx.Response(410, json={"error": {"code": "resyncRequired"}})
        page = self.changes[start : start + PAGE]
        values = [
            {"id": item_id, "deleted": {"state": "deleted"}}
            if self.files[item_id].deleted or self.files[item_id].trashed
            else self._item(self.files[item_id])
            for item_id in page
        ]
        following = start + len(page)
        if following < len(self.changes):
            return httpx.Response(
                200, json={"value": values, "@odata.nextLink": f"{base}?token={following}"}
            )
        return httpx.Response(
            200, json={"value": values, "@odata.deltaLink": f"{base}?token={len(self.changes)}"}
        )

    def _children(self, folder: FakeFile, offset: int) -> httpx.Response:
        """List the children of a folder, two per page."""
        children = self.children(folder.id)
        body: dict[str, Any] = {
            "value": [self._item(item) for item in children[offset : offset + PAGE]]
        }
        if offset + PAGE < len(children):
            body["@odata.nextLink"] = (
                f"{GRAPH}/drives/{GRAPH_DRIVE}/items/{folder.id}/children"
                f"?$skiptoken={offset + PAGE}"
            )
        return httpx.Response(200, json=body)

    def _download(self, request: httpx.Request) -> httpx.Response:
        """Serve file content; the pre-authenticated address must not receive the token."""
        if "authorization" in request.headers:
            return httpx.Response(400, text="token sent to download address")
        item = self.files.get(request.url.path.rsplit("/", 1)[-1])
        if item is None:
            return httpx.Response(404)
        return _content(request, item.content)

    @staticmethod
    def _item(item: FakeFile) -> dict[str, Any]:
        """Render a drive item."""
        document: dict[str, Any] = {
            "id": item.id,
            "name": item.name,
            "eTag": f"e-{item.id}-{item.revision}-{item.name}",
            "lastModifiedDateTime": f"2026-11-0{min(item.revision, 9)}T10:00:00Z",
            "parentReference": {"driveId": GRAPH_DRIVE, "id": item.parent},
        }
        if item.folder:
            document["folder"] = {"childCount": 0}
        else:
            document |= {
                "size": len(item.content),
                "cTag": f"c-{item.id}-{item.revision}",
                "file": {"mimeType": item.mime_type},
            }
        return document


def _content(request: httpx.Request, content: bytes) -> httpx.Response:
    """Serve content, or the requested byte range of it."""
    match = re.fullmatch(r"bytes=(\d+)-(\d*)", request.headers.get("range", ""))
    if match is None:
        return httpx.Response(200, content=content)
    start = int(match.group(1))
    end = int(match.group(2)) if match.group(2) else len(content) - 1
    return httpx.Response(206, content=content[start : end + 1])


def _query(url: str) -> dict[str, str]:
    """Return the single-valued query parameters of a URL."""
    return {key: values[0] for key, values in parse_qs(urlparse(url).query).items()}


def _challenge(verifier: str) -> str:
    """Return the S256 PKCE challenge for a verifier."""
    digest = hashlib.sha256(verifier.encode()).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode()
