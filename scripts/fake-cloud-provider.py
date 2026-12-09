"""Fake Google Drive with OAuth for development; it keeps a small folder tree in memory."""

import base64
import hashlib
import json
import os
import re
import secrets
import struct
import zlib
from dataclasses import dataclass, field
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, urlencode, urlsplit

PORT = int(os.environ.get("FAKE_CLOUD_PORT", "8000"))
CLIENT_ID = os.environ.get("FAKE_CLOUD_CLIENT_ID", "fake-client")
CLIENT_SECRET = os.environ.get("FAKE_CLOUD_CLIENT_SECRET", "")
ACCOUNT = os.environ.get("FAKE_CLOUD_ACCOUNT", "photographer@framevory.test")
FOLDER = "application/vnd.google-apps.folder"
DOCUMENT = "application/vnd.google-apps.document"
TOKEN_SECONDS = 3600
_PARENT_QUERY = re.compile(r"^'([A-Za-z0-9_-]+)' in parents")


def png(width: int, height: int, seed: int) -> bytes:
    """Draw a striped RGB image, so that each file looks different."""
    rows = bytearray()
    for y in range(height):
        rows.append(0)
        for x in range(width):
            band = ((x * (seed + 1) + y * (3 - seed % 3)) // 24) % 2
            rows += bytes(((40 + 50 * seed) % 256, 200 * band, 120 + 30 * band))

    def chunk(kind: bytes, data: bytes) -> bytes:
        return (
            struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
        )

    header = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", header)
        + chunk(b"IDAT", zlib.compress(bytes(rows)))
        + chunk(b"IEND", b"")
    )


@dataclass
class File:
    """One file or folder of the fake drive."""

    id: str
    name: str
    parent: str | None
    mime_type: str
    content: bytes = b""
    permissions: list[dict[str, Any]] = field(default_factory=list)
    revision: int = 1
    trashed: bool = False

    def resource(self) -> dict[str, Any]:
        """Return the Drive API file resource."""
        document: dict[str, Any] = {
            "id": self.id,
            "name": self.name,
            "mimeType": self.mime_type,
            "trashed": self.trashed,
            "modifiedTime": f"2026-12-0{min(self.revision, 9)}T10:00:00Z",
            "parents": [self.parent] if self.parent else [],
        }
        if self.mime_type not in (FOLDER, DOCUMENT):
            document |= {"size": str(len(self.content)), "headRevisionId": f"r{self.revision}"}
        return document


def owner() -> dict[str, Any]:
    """Return the permission of the connected account."""
    return {"type": "user", "emailAddress": ACCOUNT}


FILES = {
    item.id: item
    for item in (
        File("fake-shoot", "Shoot 2026", None, FOLDER, permissions=[owner()]),
        File(
            "beach",
            "beach.png",
            "fake-shoot",
            "image/png",
            png(320, 240, 0),
            [owner(), {"type": "user", "emailAddress": "editor@framevory.test"}],
        ),
        File(
            "forest",
            "forest.png",
            "fake-shoot",
            "image/png",
            png(320, 240, 1),
            [owner(), {"type": "group", "emailAddress": "design@framevory.test"}],
        ),
        File(
            "studio",
            "studio.png",
            "fake-shoot",
            "image/png",
            png(320, 240, 2),
            [owner(), {"type": "domain", "domain": "studio.test", "allowFileDiscovery": True}],
        ),
        File("notes", "Notes", "fake-shoot", DOCUMENT, permissions=[owner()]),
        File("day-2", "Day 2", "fake-shoot", FOLDER, permissions=[owner()]),
        File(
            "city",
            "city.png",
            "day-2",
            "image/png",
            png(320, 240, 3),
            [owner(), {"type": "anyone", "allowFileDiscovery": False}],
        ),
    )
}
CHANGES: list[str] = []
CODES: dict[str, str] = {}
REFRESH_TOKENS: set[str] = set()
ACCESS_TOKENS: set[str] = set()


def challenge(verifier: str) -> str:
    """Return the S256 PKCE challenge of a verifier."""
    digest = hashlib.sha256(verifier.encode()).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode()


class Handler(BaseHTTPRequestHandler):
    """Answer the OAuth and Drive v3 requests that Framevory sends."""

    def do_GET(self) -> None:
        """Route a read request."""
        url = urlsplit(self.path)
        query = {key: values[0] for key, values in parse_qs(url.query).items()}
        if url.path == "/health":
            self._json(HTTPStatus.OK, {"status": "ok"})
        elif url.path == "/auth":
            self._consent(query)
        elif not url.path.startswith("/drive/v3/"):
            self._json(HTTPStatus.NOT_FOUND, {"error": "not found"})
        elif self.headers.get("Authorization", "").removeprefix("Bearer ") not in ACCESS_TOKENS:
            self._json(HTTPStatus.UNAUTHORIZED, {"error": {"code": 401}})
        else:
            self._drive(url.path.removeprefix("/drive/v3"), query)

    def do_POST(self) -> None:
        """Route token, revoke and test change requests."""
        body = self.rfile.read(int(self.headers.get("Content-Length", "0"))).decode()
        url = urlsplit(self.path)
        if url.path == "/token":
            self._token({key: values[0] for key, values in parse_qs(body).items()})
        elif url.path == "/revoke":
            token = parse_qs(body).get("token", [""])[0]
            REFRESH_TOKENS.discard(token)
            self._json(HTTPStatus.OK, {})
        elif url.path.startswith("/fake/files/") and url.path[12:] in FILES:
            self._change(FILES[url.path[12:]], json.loads(body or "{}"))
        else:
            self._json(HTTPStatus.NOT_FOUND, {"error": "not found"})

    def _consent(self, query: dict[str, str]) -> None:
        """Grant access at once and return to the application with a code."""
        if query.get("client_id") != CLIENT_ID or query.get("code_challenge_method") != "S256":
            self._json(HTTPStatus.BAD_REQUEST, {"error": "invalid_request"})
            return
        code = secrets.token_urlsafe(16)
        CODES[code] = query.get("code_challenge", "")
        target = f"{query['redirect_uri']}?{urlencode({'code': code, 'state': query['state']})}"
        self.send_response(HTTPStatus.FOUND)
        self.send_header("Location", target)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def _token(self, form: dict[str, str]) -> None:
        """Exchange a code or a refresh token for an access token."""
        if form.get("client_id") != CLIENT_ID or form.get("client_secret") != CLIENT_SECRET:
            self._json(HTTPStatus.UNAUTHORIZED, {"error": "invalid_client"})
            return
        grant: dict[str, Any] = {"token_type": "Bearer", "expires_in": TOKEN_SECONDS}
        if form.get("grant_type") == "authorization_code":
            expected = CODES.pop(form.get("code", ""), None)
            if expected is None or challenge(form.get("code_verifier", "")) != expected:
                self._json(HTTPStatus.BAD_REQUEST, {"error": "invalid_grant"})
                return
            grant["refresh_token"] = secrets.token_urlsafe(24)
            REFRESH_TOKENS.add(grant["refresh_token"])
        elif form.get("refresh_token") not in REFRESH_TOKENS:
            self._json(HTTPStatus.BAD_REQUEST, {"error": "invalid_grant"})
            return
        grant["access_token"] = secrets.token_urlsafe(24)
        ACCESS_TOKENS.add(grant["access_token"])
        self._json(HTTPStatus.OK, grant)

    def _drive(self, path: str, query: dict[str, str]) -> None:
        """Answer the Drive v3 subset: about, files, permissions and changes."""
        parts = path.strip("/").split("/")
        if parts == ["about"]:
            self._json(HTTPStatus.OK, {"user": {"emailAddress": ACCOUNT}})
        elif parts == ["changes", "startPageToken"]:
            self._json(HTTPStatus.OK, {"startPageToken": str(len(CHANGES))})
        elif parts == ["changes"]:
            self._changes(query.get("pageToken", ""))
        elif parts == ["files"]:
            match = _PARENT_QUERY.match(query.get("q", ""))
            parent = match.group(1) if match else None
            files = [f.resource() for f in FILES.values() if f.parent == parent and not f.trashed]
            self._json(HTTPStatus.OK, {"files": files})
        elif len(parts) >= 2 and parts[0] == "files" and parts[1] in FILES:
            item = FILES[parts[1]]
            if parts[2:] == ["permissions"]:
                self._json(HTTPStatus.OK, {"permissions": item.permissions})
            elif query.get("alt") == "media":
                self._bytes(item.content, item.mime_type)
            else:
                self._json(HTTPStatus.OK, item.resource())
        else:
            self._json(HTTPStatus.NOT_FOUND, {"error": {"code": 404}})

    def _changes(self, token: str) -> None:
        """Return the files changed after a page token."""
        if not token.isdigit() or int(token) > len(CHANGES):
            self._json(HTTPStatus.BAD_REQUEST, {"error": {"code": 400}})
            return
        changed = dict.fromkeys(CHANGES[int(token) :])
        changes = [{"fileId": key, "file": FILES[key].resource()} for key in changed]
        self._json(HTTPStatus.OK, {"changes": changes, "newStartPageToken": str(len(CHANGES))})

    def _change(self, item: File, update: dict[str, Any]) -> None:
        """Rename, trash or edit a file, and record the change for the next sync."""
        item.name = str(update.get("name", item.name))
        item.trashed = bool(update.get("trashed", item.trashed))
        if update.get("edit"):
            item.revision += 1
            item.content = png(320, 240, item.revision + 4)
        CHANGES.append(item.id)
        self._json(HTTPStatus.OK, item.resource())

    def _json(self, status: HTTPStatus, body: dict[str, Any]) -> None:
        """Write a JSON response."""
        self._bytes(json.dumps(body).encode(), "application/json", status)

    def _bytes(self, data: bytes, content_type: str, status: HTTPStatus = HTTPStatus.OK) -> None:
        """Write a response body."""
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, format: str, *args: Any) -> None:
        """Log one line per request without tokens."""
        print(
            f"{self.command} {urlsplit(self.path).path} {args[1] if len(args) > 1 else ''}",
            flush=True,
        )


if __name__ == "__main__":
    ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()  # noqa: S104
