from typing import Any

import pytest
from fastapi import FastAPI
from httpx import AsyncClient

from fake_ai import FakeProvider, scene
from integration.search_support import alpha_team, asset_ids, names, search
from integration.support import ClientFactory, MakeUser, run_jobs, upload_file
from media_files import jpeg

pytestmark = pytest.mark.respx(assert_all_called=False)

SPRING = (
    ("fair-1.jpg", "2024:03:05 10:00:00"),
    ("fair-2.jpg", "2024:03:05 10:30:00"),
    ("fair-3.jpg", "2024:03:05 13:00:00"),
    ("fair-4.jpg", "2024:03:05 17:30:00"),
)
LATER = (("office.jpg", "2024:06:01 09:00:00"),)
AUTUMN = (
    ("party-1.jpg", "2024:10:10 19:00:00"),
    ("party-2.jpg", "2024:10:10 20:00:00"),
    ("party-3.jpg", "2024:10:10 21:00:00"),
)


async def _upload(app: FastAPI, client: AsyncClient, org_id: str, files: Any, start: int) -> None:
    """Upload dated pictures and index them."""
    for index, (name, taken) in enumerate(files, start=start):
        data = jpeg(scene("green"), taken=taken)
        await upload_file(client, org_id, name, data, key=f"event-upload-{index:04d}")
    await run_jobs(app)


async def _suggest(app: FastAPI, editor: AsyncClient, org_id: str) -> list[dict[str, Any]]:
    """Ask for suggestions, run the job and return the open suggestions."""
    response = await editor.post(f"orgs/{org_id}/events/suggest")
    assert response.status_code == 202, response.text
    await run_jobs(app)
    listed = await editor.get(f"orgs/{org_id}/events", params={"status": "suggested"})
    assert listed.status_code == 200, listed.text
    result: list[dict[str, Any]] = listed.json()
    return result


async def test_suggestions_count_only_after_an_editor_confirms_them(
    search_app: FastAPI,
    search_clients: ClientFactory,
    make_user: MakeUser,
    fake_provider: FakeProvider,
) -> None:
    """Close capture times form a suggestion; decided assets are not suggested again."""
    _root, editor, viewer, alpha = await alpha_team(search_clients, make_user)
    await _upload(search_app, editor, alpha, SPRING + LATER, 0)

    suggested = await _suggest(search_app, editor, alpha)
    assert [(item["name"], item["asset_count"], item["origin"]) for item in suggested] == [
        ("2024-03-05", 4, "suggested")
    ]
    assert suggested[0]["starts_at"].startswith("2024-03-05T10:00")
    assert (await _suggest(search_app, editor, alpha))[0]["id"] == suggested[0]["id"]
    hidden = await viewer.get(f"orgs/{alpha}/events", params={"status": "suggested"})
    assert hidden.status_code == 403
    assert (await viewer.get(f"orgs/{alpha}/events/{suggested[0]['id']}")).status_code == 404
    assert (await viewer.get(f"orgs/{alpha}/events")).json() == []
    assert (await viewer.post(f"orgs/{alpha}/events/suggest")).status_code == 403
    home = (await editor.get(f"orgs/{alpha}/home")).json()
    assert home["suggestion_count"] == 1

    event_id = suggested[0]["id"]
    confirmed = await editor.post(
        f"orgs/{alpha}/events/{event_id}/confirm", json={"name": "Spring trade fair"}
    )
    assert (confirmed.json()["status"], confirmed.json()["name"]) == (
        "confirmed",
        "Spring trade fair",
    )
    again = await editor.post(f"orgs/{alpha}/events/{event_id}/confirm", json={})
    assert (again.status_code, again.json()["code"]) == (409, "event_not_suggested")
    shown = (await viewer.get(f"orgs/{alpha}/events")).json()
    assert [(item["name"], item["asset_count"]) for item in shown] == [("Spring trade fair", 4)]
    assert shown[0]["cover_url"] is not None
    members = (await viewer.get(f"orgs/{alpha}/events/{event_id}/assets")).json()["items"]
    assert sorted(item["name"] for item in members) == [name for name, _ in SPRING]
    filtered = await search(viewer, alpha, "", filters={"event_id": event_id})
    assert sorted(names(filtered)) == [name for name, _ in SPRING]
    ids = await asset_ids(viewer, alpha)
    detail = (await viewer.get(f"orgs/{alpha}/assets/{ids['fair-1.jpg']}")).json()
    assert [item["name"] for item in detail["events"]] == ["Spring trade fair"]
    assert await _suggest(search_app, editor, alpha) == []

    await _upload(search_app, editor, alpha, AUTUMN, 10)
    party = await _suggest(search_app, editor, alpha)
    assert [item["asset_count"] for item in party] == [3]
    dismissed = await editor.post(f"orgs/{alpha}/events/{party[0]['id']}/dismiss")
    assert dismissed.json()["status"] == "dismissed"
    assert await _suggest(search_app, editor, alpha) == []
    listed = await editor.get(f"orgs/{alpha}/events", params={"status": "dismissed"})
    assert [item["name"] for item in listed.json()] == ["2024-10-10"]


async def test_editors_make_events_by_hand(
    search_app: FastAPI,
    search_clients: ClientFactory,
    make_user: MakeUser,
    fake_provider: FakeProvider,
) -> None:
    """A manual event takes its dates from its assets; viewers cannot change events."""
    root, editor, viewer, alpha = await alpha_team(search_clients, make_user)
    await _upload(search_app, editor, alpha, LATER, 0)
    ids = await asset_ids(editor, alpha)
    refused = await viewer.post(f"orgs/{alpha}/events", json={"name": "Mine"})
    assert refused.status_code == 403
    created = await editor.post(f"orgs/{alpha}/events", json={"name": "Office move"})
    assert created.status_code == 201, created.text
    event = created.json()
    assert (event["status"], event["origin"], event["starts_at"]) == ("confirmed", "manual", None)
    assert event["can_delete"] is True
    assert [item["name"] for item in (await viewer.get(f"orgs/{alpha}/events")).json()] == []
    assert [item["name"] for item in (await editor.get(f"orgs/{alpha}/events")).json()] == [
        "Office move"
    ]

    path = f"orgs/{alpha}/events/{event['id']}"
    assert (await viewer.put(f"{path}/assets/{ids['office.jpg']}")).status_code == 403
    assert (await editor.put(f"{path}/assets/{ids['office.jpg']}")).status_code == 204
    dated = (await viewer.get(path)).json()
    assert dated["starts_at"].startswith("2024-06-01T09:00")
    assert dated["can_delete"] is False
    renamed = await editor.patch(path, json={"name": "New office"})
    assert renamed.json()["name"] == "New office"
    assert (await editor.delete(f"{path}/assets/{ids['office.jpg']}")).status_code == 204
    assert (await editor.get(path)).json()["starts_at"] is None
    assert (await viewer.delete(path)).status_code == 403
    assert (await root.delete(path)).status_code == 204
    assert (await editor.get(path)).status_code == 404
