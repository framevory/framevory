import hashlib
from typing import cast
from uuid import UUID

import pytest
from fastapi import FastAPI
from sqlalchemy import select

from fake_ai import FakeProvider
from framevory.audit.models import AuditEvent
from framevory.db.context import set_worker_context
from framevory.media.models import Description, Embedding
from framevory_api.services import Services
from integration.search_support import add_library, alpha_team, asset_ids, names, search
from integration.support import ClientFactory, MakeUser, run_jobs

pytestmark = pytest.mark.respx(assert_all_called=False)

CAR, BEACH, WALK = "IMG_0001.jpg", "beach-holiday.jpg", "morning-walk.jpg"
POLICIES = {
    "sharing_enabled": True,
    "share_password_required": True,
    "share_max_days": 30,
    "viewer_downloads": True,
    "people_tags_enabled": False,
}


async def test_favorites_belong_to_each_member(
    search_app: FastAPI,
    search_clients: ClientFactory,
    make_user: MakeUser,
    fake_provider: FakeProvider,
) -> None:
    """A favorite is private to the member who marked it."""
    root, editor, viewer, alpha = await alpha_team(search_clients, make_user)
    await add_library(search_app, root, alpha)
    ids = await asset_ids(viewer, alpha)
    assert (await viewer.put(f"orgs/{alpha}/favorites/{ids[BEACH]}")).status_code == 204
    assert (await viewer.put(f"orgs/{alpha}/favorites/{ids[BEACH]}")).status_code == 204
    mine = (await viewer.get(f"orgs/{alpha}/favorites")).json()["items"]
    assert [item["name"] for item in mine] == [BEACH]
    assert (await editor.get(f"orgs/{alpha}/favorites")).json()["items"] == []
    assert (await viewer.get(f"orgs/{alpha}/assets/{ids[BEACH]}")).json()["favorite"] is True
    assert (await editor.get(f"orgs/{alpha}/assets/{ids[BEACH]}")).json()["favorite"] is False
    assert names(await search(viewer, alpha, "", filters={"favorites": True})) == [BEACH]
    assert names(await search(editor, alpha, "", filters={"favorites": True})) == []
    home = (await viewer.get(f"orgs/{alpha}/home")).json()
    assert [item["name"] for item in home["favorites"]] == [BEACH]
    assert {item["name"] for item in home["recent"]} == {CAR, BEACH, WALK}
    assert home["suggestion_count"] == 0
    assert (await viewer.delete(f"orgs/{alpha}/favorites/{ids[BEACH]}")).status_code == 204
    assert (await viewer.get(f"orgs/{alpha}/favorites")).json()["items"] == []


async def test_editors_correct_captions_with_an_optimistic_revision(
    search_app: FastAPI,
    search_clients: ClientFactory,
    make_user: MakeUser,
    fake_provider: FakeProvider,
) -> None:
    """A caption edit needs the revision the editor saw; search and vectors use the caption."""
    root, editor, viewer, alpha = await alpha_team(search_clients, make_user)
    await add_library(search_app, root, alpha)
    ids = await asset_ids(editor, alpha)
    path = f"orgs/{alpha}/assets/{ids[WALK]}"
    before = (await editor.get(path)).json()
    assert (before["caption"], before["revision"]) == (None, 1)
    refused = await viewer.patch(path, json={"revision": 1, "caption": "Hello"})
    assert refused.status_code == 403
    edited = await editor.patch(
        path, json={"revision": 1, "caption": "  Harbour festival with lanterns  "}
    )
    assert edited.status_code == 200, edited.text
    assert (edited.json()["caption"], edited.json()["revision"]) == (
        "Harbour festival with lanterns",
        2,
    )
    stale = await root.patch(path, json={"revision": 1, "caption": "Other"})
    assert (stale.status_code, stale.json()["code"]) == (409, "edit_conflict")
    assert names(await search(viewer, alpha, "lanterns", parse_query=False)) == [WALK]
    hit = (await search(viewer, alpha, "lanterns", parse_query=False))["hits"][0]
    assert hit["summary"] == "Harbour festival with lanterns"

    await run_jobs(search_app)
    services = cast("Services", search_app.state.services)
    async with services.session_factory() as db, db.begin():
        await set_worker_context(db, UUID(alpha))
        text = await db.scalar(
            select(Description.text).where(Description.asset_id == UUID(ids[WALK]))
        )
        digest = await db.scalar(
            select(Embedding.text_sha256).where(Embedding.asset_id == UUID(ids[WALK]))
        )
    expected = f"Harbour festival with lanterns\n{text}"
    assert digest == hashlib.sha256(expected.encode()).digest()

    cleared = await editor.patch(path, json={"revision": 2, "caption": ""})
    assert (cleared.json()["caption"], cleared.json()["revision"]) == (None, 3)
    await run_jobs(search_app)
    assert names(await search(viewer, alpha, "lanterns", parse_query=False)) == []


async def test_admins_set_policies_and_viewers_follow_them(
    search_app: FastAPI,
    search_clients: ClientFactory,
    make_user: MakeUser,
    fake_provider: FakeProvider,
) -> None:
    """Only admins change policies; turning off viewer downloads stops viewers only."""
    root, editor, viewer, alpha = await alpha_team(search_clients, make_user)
    await add_library(search_app, root, alpha)
    ids = await asset_ids(viewer, alpha)
    assert (await viewer.get(f"orgs/{alpha}/policies")).json() == POLICIES
    refused = await editor.put(f"orgs/{alpha}/policies", json=POLICIES)
    assert refused.status_code == 403
    invalid = await root.put(f"orgs/{alpha}/policies", json={**POLICIES, "share_max_days": 0})
    assert invalid.status_code == 422
    changed = await root.put(f"orgs/{alpha}/policies", json={**POLICIES, "viewer_downloads": False})
    assert changed.json()["viewer_downloads"] is False

    download = await viewer.get(f"orgs/{alpha}/assets/{ids[CAR]}/download")
    assert (download.status_code, download.json()["code"]) == (403, "downloads_disabled")
    assert (await viewer.get(f"orgs/{alpha}/assets/{ids[CAR]}/preview")).status_code == 200
    assert (await viewer.get(f"orgs/{alpha}/assets/{ids[CAR]}")).json()["download_allowed"] is False
    assert (await editor.get(f"orgs/{alpha}/assets/{ids[CAR]}/download")).status_code == 200
    assert (await editor.get(f"orgs/{alpha}/assets/{ids[CAR]}")).json()["download_allowed"] is True


async def test_people_tags_are_manual_opt_in_and_erasable(
    search_app: FastAPI,
    search_clients: ClientFactory,
    make_user: MakeUser,
    fake_provider: FakeProvider,
) -> None:
    """People tags are off by default, made by hand, and deleting a person erases every tag."""
    root, editor, viewer, alpha = await alpha_team(search_clients, make_user)
    await add_library(search_app, root, alpha)
    ids = await asset_ids(viewer, alpha)
    off = await viewer.get(f"orgs/{alpha}/people")
    assert (off.status_code, off.json()["code"]) == (403, "people_tags_disabled")
    filtered = await viewer.post(f"orgs/{alpha}/search", json={"filters": {"person_id": ids[CAR]}})
    assert filtered.status_code == 403

    await root.put(f"orgs/{alpha}/policies", json={**POLICIES, "people_tags_enabled": True})
    refused = await editor.post(f"orgs/{alpha}/people", json={"name": "Ada Lovelace"})
    assert refused.status_code == 403
    created = await root.post(
        f"orgs/{alpha}/people", json={"name": "Ada Lovelace", "directory_ref": "E-100"}
    )
    assert created.status_code == 201, created.text
    person = created.json()
    taken = await root.post(
        f"orgs/{alpha}/people", json={"name": "Another Ada", "directory_ref": "E-100"}
    )
    assert (taken.status_code, taken.json()["code"]) == (409, "directory_ref_taken")

    tag = f"orgs/{alpha}/assets/{ids[BEACH]}/people/{person['id']}"
    assert (await viewer.put(tag)).status_code == 403
    assert (await editor.put(tag)).status_code == 204
    detail = (await viewer.get(f"orgs/{alpha}/assets/{ids[BEACH]}")).json()
    assert [item["name"] for item in detail["people"]] == ["Ada Lovelace"]
    listed = (await viewer.get(f"orgs/{alpha}/people")).json()
    assert [(item["name"], item["asset_count"]) for item in listed] == [("Ada Lovelace", 1)]
    tagged = await search(viewer, alpha, "", filters={"person_id": person["id"]})
    assert names(tagged) == [BEACH]
    pictures = (await viewer.get(f"orgs/{alpha}/people/{person['id']}/assets")).json()
    assert [item["name"] for item in pictures["items"]] == [BEACH]

    assert (await root.delete(f"orgs/{alpha}/people/{person['id']}")).status_code == 204
    assert (await viewer.get(f"orgs/{alpha}/assets/{ids[BEACH]}")).json()["people"] == []
    assert (await viewer.get(f"orgs/{alpha}/people")).json() == []

    services = cast("Services", search_app.state.services)
    async with services.session_factory() as db, db.begin():
        await set_worker_context(db, UUID(alpha))
        details = await db.scalars(
            select(AuditEvent.details).where(AuditEvent.action.like("person.%"))
        )
        logged = str(list(details))
    assert "Ada" not in logged
    assert "E-100" not in logged


async def test_instance_admins_see_health_and_jobs(
    search_app: FastAPI,
    search_clients: ClientFactory,
    make_user: MakeUser,
    fake_provider: FakeProvider,
) -> None:
    """Health and job counts are for instance admins and carry no content."""
    root, editor, _viewer, alpha = await alpha_team(search_clients, make_user)
    await add_library(search_app, root, alpha)
    health = await root.get("admin/health")
    assert health.status_code == 200, health.text
    assert [(item["name"], item["status"]) for item in health.json()["checks"]] == [
        ("database", "ok"),
        ("redis", "ok"),
        ("storage", "ok"),
    ]
    assert [
        (item["task"], item["status"], item["provider"], item["model"])
        for item in health.json()["ai"]
    ] == [
        ("vision", "ready", "openai", "vision-model"),
        ("embedding", "ready", "openai", "embed-model"),
        ("assistant", "ready", "openai", "chat-model"),
        ("transcription", "not_configured", None, None),
    ]
    assert "instance-key" not in health.text
    assert (await editor.get("admin/health")).status_code == 403
    jobs = (await root.get("admin/jobs")).json()
    counts = {(item["kind"], item["state"]): item["count"] for item in jobs["counts"]}
    assert counts[("upload.verify", "succeeded")] == 3
    assert jobs["failed"] == []
    assert (await editor.get("admin/jobs")).status_code == 403
