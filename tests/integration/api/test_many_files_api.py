import io
import zipfile
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest
from fastapi import FastAPI
from httpx import AsyncClient, Response
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from fake_ai import FakeProvider, scene
from integration.search_support import add_library, alpha_team, asset_ids
from integration.support import ClientFactory, MakeUser, run_jobs, upload_file
from media_files import jpeg

pytestmark = pytest.mark.respx(assert_all_called=False)

CAR, BEACH, WALK = "IMG_0001.jpg", "beach-holiday.jpg", "morning-walk.jpg"


async def _names(client: AsyncClient, path: str) -> set[str]:
    """Return the names of the assets in a list."""
    return {item["name"] for item in (await client.get(path)).json()["items"]}


async def _send(client: AsyncClient, path: str, ids: list[str]) -> tuple[int, str | None]:
    """Send asset ids to an action and return the status and the error code."""
    response = await client.post(path, json={"asset_ids": ids})
    return response.status_code, response.json()["code"] if response.content else None


async def test_collections_change_with_many_files(
    search_app: FastAPI,
    search_clients: ClientFactory,
    make_user: MakeUser,
    fake_provider: FakeProvider,
    owner_engine: AsyncEngine,
) -> None:
    """Editors add and remove many files at once; one hidden file refuses the whole request."""
    root, editor, viewer, alpha = await alpha_team(search_clients, make_user)
    await add_library(search_app, root, alpha)
    ids = await asset_ids(root, alpha)
    collection = (await editor.post(f"orgs/{alpha}/collections", json={"name": "Fair"})).json()
    assets = f"orgs/{alpha}/collections/{collection['id']}/assets"
    assert await _send(viewer, assets, [ids[CAR]]) == (403, "forbidden")
    assert await _send(editor, assets, []) == (422, "validation_error")
    assert await _send(editor, assets, [str(uuid4()) for _ in range(201)]) == (
        422,
        "validation_error",
    )
    assert await _send(editor, assets, [ids[CAR], str(uuid4())]) == (404, "not_found")
    assert await _names(editor, assets) == set()

    assert await _send(editor, assets, [ids[CAR], ids[BEACH], ids[CAR]]) == (204, None)
    assert await _send(editor, assets, [ids[BEACH], ids[WALK]]) == (204, None)
    assert await _names(viewer, assets) == {CAR, BEACH, WALK}
    assert await _send(viewer, f"{assets}/remove", [ids[CAR]]) == (403, "forbidden")
    assert await _send(editor, f"{assets}/remove", [ids[CAR], ids[WALK]]) == (204, None)
    assert await _names(viewer, assets) == {BEACH}
    assert await _send(editor, f"{assets}/remove", [ids[CAR]]) == (404, "not_found")

    body = {"name": "Press", "asset_ids": [ids[CAR], str(uuid4())]}
    assert (await editor.post(f"orgs/{alpha}/collections", json=body)).status_code == 404
    listed = (await editor.get(f"orgs/{alpha}/collections")).json()
    assert [item["name"] for item in listed] == ["Fair"]
    body["asset_ids"] = [ids[CAR], ids[WALK]]
    made = (await editor.post(f"orgs/{alpha}/collections", json=body)).json()
    assert (made["name"], made["asset_count"]) == ("Press", 2)
    async with owner_engine.connect() as connection:
        rows = await connection.execute(
            text(
                "SELECT action, count(*) FROM audit_events"
                " WHERE action LIKE 'collection.asset%' GROUP BY action"
            )
        )
        assert dict(rows.all()) == {"collection.asset_add": 5, "collection.asset_remove": 2}


async def test_favorites_and_events_change_with_many_files(
    search_app: FastAPI,
    search_clients: ClientFactory,
    make_user: MakeUser,
    fake_provider: FakeProvider,
) -> None:
    """Each member marks many favorites; editors take many files out of an event."""
    root, editor, viewer, alpha = await alpha_team(search_clients, make_user)
    await add_library(search_app, root, alpha)
    ids = await asset_ids(root, alpha)
    favorites = f"orgs/{alpha}/favorites"
    assert await _send(viewer, favorites, [ids[CAR], ids[BEACH]]) == (204, None)
    assert await _send(viewer, favorites, [ids[BEACH], ids[WALK]]) == (204, None)
    assert await _send(viewer, favorites, [str(uuid4())]) == (404, "not_found")
    assert await _names(viewer, favorites) == {CAR, BEACH, WALK}
    assert await _names(editor, favorites) == set()
    assert await _send(viewer, f"{favorites}/remove", [ids[CAR], ids[WALK]]) == (204, None)
    assert await _names(viewer, favorites) == {BEACH}

    event = (await editor.post(f"orgs/{alpha}/events", json={"name": "Trip"})).json()
    assets = f"orgs/{alpha}/events/{event['id']}/assets"
    for name in (CAR, BEACH, WALK):
        assert (await editor.put(f"{assets}/{ids[name]}")).status_code == 204
    assert await _send(viewer, f"{assets}/remove", [ids[CAR]]) == (403, "forbidden")
    assert await _send(editor, f"{assets}/remove", [ids[CAR], ids[BEACH]]) == (204, None)
    assert await _names(viewer, assets) == {WALK}
    assert await _send(editor, f"{assets}/remove", [ids[CAR]]) == (404, "not_found")
    changed = (await viewer.get(f"orgs/{alpha}/events/{event['id']}")).json()
    assert changed["starts_at"] == changed["ends_at"]


def _files(response: Response) -> dict[str, bytes]:
    """Return the files of a ZIP response after a check of their sums."""
    assert response.status_code == 200, response.text
    archive = zipfile.ZipFile(io.BytesIO(response.content))
    assert archive.testzip() is None
    return {name: archive.read(name) for name in archive.namelist()}


async def test_many_originals_come_as_one_zip_file(
    storage_app: FastAPI,
    storage_client: ClientFactory,
    make_user: MakeUser,
    media_root: Path,
    owner_engine: AsyncEngine,
) -> None:
    """The ZIP file has the originals of all sources and names the files it could not read."""
    root, _, viewer, alpha = await alpha_team(storage_client, make_user)
    pictures = [jpeg(scene(color, 320, 240)) for color in ("red", "green", "blue")]
    await upload_file(root, alpha, "photo.jpg", pictures[0], key="many-files-0001")
    await upload_file(root, alpha, "photo.jpg", pictures[1], key="many-files-0002")
    (media_root / "photo.jpg").write_bytes(pictures[2])
    (media_root / "gone.jpg").write_bytes(pictures[2] + b"gone")
    body: dict[str, Any] = {"kind": "local", "name": "Disk", "root_id": "media"}
    assert (await root.post(f"orgs/{alpha}/sources", json=body)).status_code == 201
    await run_jobs(storage_app)
    listed = (await viewer.get(f"orgs/{alpha}/assets")).json()["items"]
    assert len(listed) == 4
    (media_root / "gone.jpg").unlink()

    path = f"orgs/{alpha}/assets/archive"
    everything = {"ids": ",".join(item["id"] for item in listed)}
    response = await viewer.get(path, params=everything)
    assert response.headers["content-type"] == "application/zip"
    assert 'filename="alpha-files.zip"' in response.headers["content-disposition"]
    files = _files(response)
    note = files.pop("not-included.txt").decode()
    assert "gone.jpg" in note
    assert set(files) == {"photo.jpg", "photo (2).jpg", "photo (3).jpg"}
    assert sorted(files.values()) == sorted(pictures)
    async with owner_engine.connect() as connection:
        sent = await connection.scalar(
            text("SELECT sum(quantity) FROM usage_records WHERE kind = 'egress_bytes'")
        )
    assert sent == len(response.content)

    for ids in ("", "x", ",".join([listed[0]["id"]] * 201)):
        assert (await viewer.get(path, params={"ids": ids})).status_code == 422
    unknown = await viewer.get(path, params={"ids": f"{listed[0]['id']},{uuid4()}"})
    assert unknown.status_code == 404
    policies = (await root.get(f"orgs/{alpha}/policies")).json()
    await root.put(f"orgs/{alpha}/policies", json={**policies, "viewer_downloads": False})
    assert (await viewer.get(path, params=everything)).status_code == 403
    assert (await root.get(path, params=everything)).status_code == 200
