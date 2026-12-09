from datetime import timedelta
from typing import Any, cast
from uuid import UUID

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import update

from fake_ai import FakeProvider
from framevory.common.clock import utcnow
from framevory.db.context import set_worker_context
from framevory.shares.models import Share
from framevory_api.services import Services
from integration.search_support import add_library, alpha_team, asset_ids
from integration.support import ClientFactory, MakeUser

pytestmark = pytest.mark.respx(assert_all_called=False)

CAR, BEACH, WALK = "IMG_0001.jpg", "beach-holiday.jpg", "morning-walk.jpg"
PASSWORD = "harbour-lights"
POLICIES = {
    "sharing_enabled": True,
    "share_password_required": True,
    "share_max_days": 30,
    "viewer_downloads": True,
    "people_tags_enabled": False,
}


async def _share(client: AsyncClient, org_id: str, **body: Any) -> dict[str, Any]:
    """Create a share link and return its description with the one-time address."""
    response = await client.post(
        f"orgs/{org_id}/shares", json={"expires_in_days": 7, "password": PASSWORD, **body}
    )
    assert response.status_code == 201, response.text
    return cast("dict[str, Any]", response.json())


def _token(created: dict[str, Any]) -> str:
    """Return the token that the share address carries in its fragment."""
    return str(created["url"]).split("/s#", 1)[1]


async def _open(
    client: AsyncClient, created: dict[str, Any], password: str | None = PASSWORD
) -> int:
    """Open a link in a browser without an account and return the status."""
    response = await client.post(
        "public/shares/session", json={"token": _token(created), "password": password}
    )
    return response.status_code


async def _set_share(app: FastAPI, org_id: str, share_id: str, **values: Any) -> None:
    """Change a stored share directly, as time or an operator would."""
    services = cast("Services", app.state.services)
    async with services.session_factory() as db, db.begin():
        await set_worker_context(db, UUID(org_id))
        await db.execute(update(Share).where(Share.id == UUID(share_id)).values(**values))


async def test_a_password_link_shows_a_collection_until_it_is_revoked(
    search_app: FastAPI,
    search_clients: ClientFactory,
    make_user: MakeUser,
    fake_provider: FakeProvider,
) -> None:
    """Visitors need the password; every request checks the link again, so revocation is instant."""
    root, editor, viewer, alpha = await alpha_team(search_clients, make_user)
    await add_library(search_app, root, alpha)
    ids = await asset_ids(root, alpha)
    fair = (await editor.post(f"orgs/{alpha}/collections", json={"name": "Trade fair"})).json()
    for name in (CAR, BEACH):
        await editor.put(f"orgs/{alpha}/collections/{fair['id']}/assets/{ids[name]}")

    target = {"target_type": "collection", "target_id": fair["id"]}
    refused = await viewer.post(
        f"orgs/{alpha}/shares", json={**target, "expires_in_days": 7, "password": PASSWORD}
    )
    assert refused.status_code == 403
    no_password = await editor.post(f"orgs/{alpha}/shares", json={**target, "expires_in_days": 7})
    assert (no_password.status_code, no_password.json()["code"]) == (422, "password_required")
    too_long = await editor.post(
        f"orgs/{alpha}/shares", json={**target, "expires_in_days": 31, "password": PASSWORD}
    )
    assert (too_long.status_code, too_long.json()["code"]) == (422, "share_too_long")
    created = await _share(editor, alpha, **target)
    assert (created["status"], created["has_password"], created["target_name"]) == (
        "active",
        True,
        "Trade fair",
    )
    assert "token" not in str((await editor.get(f"orgs/{alpha}/shares")).json())

    visitor = search_clients()
    session = await visitor.get("public/shares/current")
    assert (session.status_code, session.json()["code"]) == (401, "share_session_required")
    needs = await visitor.post("public/shares/session", json={"token": _token(created)})
    assert (needs.status_code, needs.json()["code"]) == (401, "share_password_required")
    wrong = await visitor.post(
        "public/shares/session", json={"token": _token(created), "password": "not it at all"}
    )
    assert (wrong.status_code, wrong.json()["code"]) == (401, "share_password_invalid")
    opened = await visitor.post(
        "public/shares/session", json={"token": _token(created), "password": PASSWORD}
    )
    assert opened.status_code == 200, opened.text
    assert opened.json()["name"] == "Trade fair"
    assert opened.headers["cache-control"] == "no-store"
    assert opened.headers["referrer-policy"] == "no-referrer"
    assert "httponly" in opened.headers["set-cookie"].lower()

    page = (await visitor.get("public/shares/current/assets")).json()
    assert sorted(item["name"] for item in page["items"]) == [CAR, BEACH]
    assert all(item["download_url"] is None for item in page["items"])
    shown = page["items"][0]
    thumbnail = await visitor.get(shown["thumbnail_url"].removeprefix("/api/v1/"))
    assert thumbnail.status_code == 200
    assert thumbnail.headers["cache-control"] == "private, no-cache"
    download = await visitor.get(f"public/shares/current/assets/{shown['id']}/download")
    assert (download.status_code, download.json()["code"]) == (403, "share_no_download")
    outside = await visitor.get(f"public/shares/current/assets/{ids[WALK]}/thumbnail")
    assert outside.status_code == 404
    assert (await visitor.get(f"orgs/{alpha}/assets")).status_code == 401

    assert (await viewer.delete(f"orgs/{alpha}/shares/{created['id']}")).status_code == 403
    assert (await editor.delete(f"orgs/{alpha}/shares/{created['id']}")).status_code == 204
    gone = await visitor.get("public/shares/current/assets")
    assert (gone.status_code, gone.json()["code"]) == (404, "share_unavailable")
    assert (await visitor.get(shown["thumbnail_url"].removeprefix("/api/v1/"))).status_code == 404
    assert await _open(search_clients(), created) == 404
    listed = (await editor.get(f"orgs/{alpha}/shares")).json()
    assert [item["status"] for item in listed] == ["revoked"]


async def test_links_stop_when_their_conditions_change(
    search_app: FastAPI,
    search_clients: ClientFactory,
    make_user: MakeUser,
    fake_provider: FakeProvider,
) -> None:
    """Expiry, the sharing policy, the creator's membership and new restrictions all end a link."""
    root, editor, _viewer, alpha = await alpha_team(search_clients, make_user)
    await add_library(search_app, root, alpha)
    ids = await asset_ids(root, alpha)
    await root.put(f"orgs/{alpha}/policies", json={**POLICIES, "share_password_required": False})
    asset_link = await _share(
        editor,
        alpha,
        target_type="asset",
        target_id=ids[BEACH],
        password=None,
        allow_download=True,
    )
    assert asset_link["has_password"] is False
    visitor = search_clients()
    assert await _open(visitor, asset_link, None) == 200
    page = (await visitor.get("public/shares/current/assets")).json()
    assert [item["name"] for item in page["items"]] == [BEACH]
    download = await visitor.get(page["items"][0]["download_url"].removeprefix("/api/v1/"))
    assert download.status_code == 200
    assert download.headers["referrer-policy"] == "no-referrer"

    restricted = (await root.post(f"orgs/{alpha}/collections", json={"name": "Secret"})).json()
    await root.put(f"orgs/{alpha}/collections/{restricted['id']}/assets/{ids[BEACH]}")
    await root.put(
        f"orgs/{alpha}/collections/{restricted['id']}/access",
        json={"restricted": True, "group_ids": []},
    )
    assert (await visitor.get("public/shares/current")).status_code == 404
    await root.delete(f"orgs/{alpha}/collections/{restricted['id']}")
    assert (await visitor.get("public/shares/current")).status_code == 200

    await root.put(f"orgs/{alpha}/policies", json={**POLICIES, "sharing_enabled": False})
    assert (await visitor.get("public/shares/current")).status_code == 404
    refused = await editor.post(
        f"orgs/{alpha}/shares",
        json={"target_type": "asset", "target_id": ids[CAR], "expires_in_days": 1},
    )
    assert (refused.status_code, refused.json()["code"]) == (403, "sharing_disabled")
    await root.put(f"orgs/{alpha}/policies", json={**POLICIES, "share_password_required": False})
    assert (await visitor.get("public/shares/current")).status_code == 200

    await _set_share(
        search_app, alpha, asset_link["id"], expires_at=utcnow() - timedelta(minutes=1)
    )
    assert (await visitor.get("public/shares/current")).status_code == 404
    await _set_share(search_app, alpha, asset_link["id"], expires_at=utcnow() + timedelta(days=1))
    assert (await visitor.get("public/shares/current")).status_code == 200

    me = (await editor.get("me")).json()
    assert (await root.delete(f"orgs/{alpha}/members/{me['id']}")).status_code == 204
    assert (await visitor.get("public/shares/current")).status_code == 404


async def test_share_sessions_resist_guessing_and_forgery(
    search_app: FastAPI,
    search_clients: ClientFactory,
    make_user: MakeUser,
    fake_provider: FakeProvider,
) -> None:
    """Wrong passwords are rate limited and a forged cookie opens nothing."""
    root, editor, _viewer, alpha = await alpha_team(search_clients, make_user)
    await add_library(search_app, root, alpha)
    ids = await asset_ids(root, alpha)
    created = await _share(editor, alpha, target_type="asset", target_id=ids[CAR])
    guesser = search_clients()
    for _ in range(10):
        assert await _open(guesser, created, "wrong password") == 401
    limited = await guesser.post(
        "public/shares/session", json={"token": _token(created), "password": PASSWORD}
    )
    assert (limited.status_code, limited.json()["code"]) == (429, "rate_limited")
    unknown = await guesser.post(
        "public/shares/session", json={"token": "x" * 43, "password": PASSWORD}
    )
    assert (unknown.status_code, unknown.json()["code"]) == (404, "share_unavailable")

    forger = search_clients()
    forger.cookies.set(
        "fv_share",
        f"{created['id']}.{alpha}.9999999999.forged-signature",
        path="/api/v1/public/shares",
    )
    forged = await forger.get("public/shares/current")
    assert (forged.status_code, forged.json()["code"]) == (401, "share_session_required")
