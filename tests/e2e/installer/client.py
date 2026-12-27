"""Sign in, upload a photo and check it; runs inside the api container of the test server."""

import base64
import hashlib
import io
import json
import os
import sys
import time
import urllib.error
import urllib.request
import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from PIL import Image, ImageDraw

API = "http://127.0.0.1:8000/api/v1/"
UPLOAD_SECONDS = 180
UPDATE_SECONDS = 90
SECOND = "second"
JSON = "application/json"


class Session:
    """A signed-in API session that sends its cookies and CSRF token."""

    def __init__(self, email: str, password: str) -> None:
        self.cookies: dict[str, str] = {}
        self.csrf = ""
        started = self.call("POST", "auth/login", {"email": email, "password": password})
        self.csrf = started["csrf_token"]
        self.org = next(org["id"] for org in self.call("GET", "orgs") if org["slug"] != SECOND)

    def request(
        self, method: str, path: str, data: bytes | None, headers: dict[str, str]
    ) -> tuple[int, bytes]:
        """Send one request and keep the cookies it sets."""
        headers = {**headers, "X-CSRF-Token": self.csrf}
        if self.cookies:
            headers["Cookie"] = "; ".join(f"{name}={value}" for name, value in self.cookies.items())
        request = urllib.request.Request(API + path, data, headers, method=method)  # noqa: S310
        try:
            with urllib.request.urlopen(request, timeout=60) as response:  # noqa: S310
                for header in response.headers.get_all("Set-Cookie") or []:
                    name, _, rest = header.partition("=")
                    self.cookies[name] = rest.split(";", 1)[0]
                return response.status, response.read()
        except urllib.error.HTTPError as error:
            return error.code, error.read()

    def call(self, method: str, path: str, body: Any = None) -> Any:
        """Send JSON and return the JSON answer of a successful request."""
        data = None if body is None else json.dumps(body).encode()
        status, answer = self.request(method, path, data, {"Content-Type": JSON})
        if status >= 400:
            raise SystemExit(f"{method} {path} answered {status}: {answer[:300]!r}")
        return json.loads(answer) if answer else None


def photo() -> bytes:
    """Draw a small JPEG that is different on each call."""
    marker = uuid.uuid4()
    image = Image.linear_gradient("L").resize((320, 240)).convert("RGB")
    draw = ImageDraw.Draw(image)
    draw.rectangle((40, 40, 160, 120), fill=(marker.bytes[0], marker.bytes[1], marker.bytes[2]))
    draw.text((10, 200), marker.hex, fill="white")
    buffer = io.BytesIO()
    image.save(buffer, "JPEG", quality=90)
    return buffer.getvalue()


def seed(session: Session) -> None:
    """Upload one photo and print its asset id and SHA-256."""
    data = photo()
    digest = hashlib.sha256(data).hexdigest()
    uploads = f"orgs/{session.org}/uploads"
    upload = session.call(
        "POST",
        uploads,
        {
            "name": f"e2e-{digest[:8]}.jpg",
            "size": len(data),
            "media_type": "image/jpeg",
            "sha256": digest,
            "idempotency_key": uuid.uuid4().hex,
        },
    )
    size = upload["part_size"]
    for number in range(1, upload["part_count"] + 1):
        chunk = data[(number - 1) * size : number * size]
        part_digest = base64.b64encode(hashlib.sha256(chunk).digest()).decode()
        headers = {
            "Content-Type": "application/octet-stream",
            "Content-Digest": f"sha-256=:{part_digest}:",
        }
        status, answer = session.request(
            "PUT", f"{uploads}/{upload['id']}/parts/{number}", chunk, headers
        )
        if status >= 400:
            raise SystemExit(f"part {number} answered {status}: {answer[:300]!r}")
    session.call("POST", f"{uploads}/{upload['id']}/complete")
    deadline = time.monotonic() + UPLOAD_SECONDS
    while time.monotonic() < deadline:
        state = session.call("GET", f"{uploads}/{upload['id']}")
        if state["status"] == "completed" and state["asset_id"]:
            print(state["asset_id"], digest)
            return
        if state["status"] in {"failed", "aborted"}:
            raise SystemExit(f"the upload ended as {state['status']}: {state['error_code']}")
        time.sleep(2)
    raise SystemExit("the upload did not complete in time")


def check(session: Session, asset_id: str, digest: str) -> None:
    """Download the original of an asset and compare its SHA-256."""
    status, data = session.request(
        "GET", f"orgs/{session.org}/assets/{asset_id}/download", None, {}
    )
    if status != 200 or hashlib.sha256(data).hexdigest() != digest:
        raise SystemExit(f"asset {asset_id} is not intact (status {status})")
    print(f"asset {asset_id} is intact")


def missing(session: Session, asset_id: str) -> None:
    """Confirm that an asset does not exist."""
    status, _ = session.request("GET", f"orgs/{session.org}/assets/{asset_id}", None, {})
    if status != 404:
        raise SystemExit(f"asset {asset_id} answered {status}, not 404")
    print(f"asset {asset_id} does not exist")


def isolated(session: Session, asset_id: str) -> None:
    """Confirm that a second organization does not find an asset of the first one."""
    slugs = {org["slug"]: org["id"] for org in session.call("GET", "orgs")}
    second = (
        slugs.get(SECOND) or session.call("POST", "orgs", {"name": "Second", "slug": SECOND})["id"]
    )
    status, _ = session.request("GET", f"orgs/{second}/assets/{asset_id}", None, {})
    if status != 404:
        raise SystemExit(f"asset {asset_id} answered {status} in the second organization")
    print(f"asset {asset_id} stays in its organization")


def wait_for_updates(session: Session, ready: Callable[[Any], bool], wanted: str) -> None:
    """Read the update page until it shows what the test wants."""
    deadline = time.monotonic() + UPDATE_SECONDS
    while True:
        updates = session.call("GET", "admin/updates")
        if ready(updates):
            print(f"the update page shows {wanted}")
            return
        if time.monotonic() > deadline:
            raise SystemExit(f"the update page does not show {wanted}: {updates}")
        time.sleep(2)


def available(session: Session, version: str) -> None:
    """Wait until the instance offers a version."""
    wait_for_updates(
        session,
        lambda updates: (updates["available"] or {}).get("version") == version,
        f"the new version {version}",
    )


def start(session: Session, version: str) -> None:
    """Start an update like the button does; a wrong password must not start it."""
    body = {"version": version, "password": "not the password"}
    status, _ = session.request(
        "POST", "admin/updates/start", json.dumps(body).encode(), {"Content-Type": JSON}
    )
    if status != 401:
        raise SystemExit(f"a start with a wrong password answered {status}")
    body["password"] = os.environ["E2E_PASSWORD"]
    session.call("POST", "admin/updates/start", body)
    print(f"the update to {version} is requested")


def automatic(session: Session) -> None:
    """Turn automatic updates on for the hour of now."""
    session.call(
        "PUT",
        "admin/updates/settings",
        {"check": True, "automatic": True, "hour": datetime.now(UTC).hour, "time_zone": "UTC"},
    )
    print("automatic updates are on")


def updated(session: Session, version: str, trigger: str, state: str, step: str) -> None:
    """Wait until the history starts with the result of an update."""
    wanted = {"to_version": version, "trigger": trigger, "state": state, "step": step}
    wait_for_updates(
        session,
        lambda updates: (
            bool(updates["history"]) and wanted.items() <= updates["history"][0].items()
        ),
        f"{wanted}",
    )


def stopped(session: Session, version: str) -> None:
    """Confirm that one automatic update failed and that no other one started."""
    updates = session.call("GET", "admin/updates")
    runs = [run for run in updates["history"] if run["trigger"] == "automatic"]
    failure = updates["failure"] or {}
    if failure.get("to_version") != version or updates["active"] or len(runs) != 1:
        raise SystemExit(f"automatic updates did not stop: {updates}")
    print("automatic updates are stopped")


COMMANDS: dict[str, Callable[..., None]] = {
    "seed": seed,
    "check": check,
    "missing": missing,
    "isolated": isolated,
    "available": available,
    "start": start,
    "automatic": automatic,
    "updated": updated,
    "stopped": stopped,
}


def main() -> None:
    """Run one of the commands with its arguments."""
    session = Session(os.environ["E2E_EMAIL"], os.environ["E2E_PASSWORD"])
    command, *arguments = sys.argv[1:]
    if command not in COMMANDS:
        raise SystemExit(f"unknown command {command}")
    COMMANDS[command](session, *arguments)


if __name__ == "__main__":
    main()
