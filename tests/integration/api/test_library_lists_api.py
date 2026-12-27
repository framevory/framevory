from itertools import pairwise
from typing import Any

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from fake_ai import FakeProvider
from integration.search_support import add_library, alpha_team, asset_ids
from integration.support import ClientFactory, MakeUser

pytestmark = pytest.mark.respx(assert_all_called=False)

CAR, BEACH, WALK = "IMG_0001.jpg", "beach-holiday.jpg", "morning-walk.jpg"
ORDERS = {
    "newest": [WALK, BEACH, CAR],
    "oldest": [CAR, BEACH, WALK],
    "date": [WALK, BEACH, CAR],
    "name": [BEACH, CAR, WALK],
}


async def _names(client: AsyncClient, org_id: str, **query: Any) -> list[str]:
    """Return the names of a library list and check that the count agrees."""
    page = await client.get(f"orgs/{org_id}/assets", params=query)
    assert page.status_code == 200, page.text
    names = [item["name"] for item in page.json()["items"]]
    count = await client.get(f"orgs/{org_id}/assets/count", params=query)
    assert count.json() == {"count": len(names)}
    return names


async def test_the_library_has_filters_and_a_count(
    search_app: FastAPI,
    search_clients: ClientFactory,
    make_user: MakeUser,
    fake_provider: FakeProvider,
) -> None:
    """Each filter narrows the list and the count; wrong values are refused."""
    root, editor, viewer, alpha = await alpha_team(search_clients, make_user)
    await add_library(search_app, root, alpha)
    ids = await asset_ids(root, alpha)
    url = f"orgs/{alpha}/assets"
    collection = (await editor.post(f"orgs/{alpha}/collections", json={"name": "Fair"})).json()
    for name in (CAR, WALK):
        await editor.put(f"orgs/{alpha}/collections/{collection['id']}/assets/{ids[name]}")
    await viewer.put(f"orgs/{alpha}/favorites/{ids[BEACH]}")

    assert await _names(viewer, alpha) == [WALK, BEACH, CAR]
    assert await _names(viewer, alpha, media="image") == [WALK, BEACH, CAR]
    assert await _names(viewer, alpha, media="video") == []
    assert await _names(viewer, alpha, orientation="portrait") == [WALK]
    assert await _names(viewer, alpha, captured_from="2024-01-01") == [WALK, BEACH]
    dates = {"captured_from": "2024-07-15", "captured_to": "2024-07-15"}
    assert await _names(viewer, alpha, **dates) == [BEACH]
    assert await _names(viewer, alpha, collection_id=collection["id"]) == [WALK, CAR]
    assert await _names(viewer, alpha, favorites=True) == [BEACH]
    assert await _names(editor, alpha, favorites=True) == []
    assert await _names(viewer, alpha, status="failed") == []

    wrong = {"captured_from": "2024-02-01", "captured_to": "2024-01-01"}
    for query in (wrong, {"sort": "size"}, {"media": "audio"}, {"limit": 0}):
        assert (await viewer.get(url, params=query)).status_code == 422
    person = await viewer.get(url, params={"person_id": ids[CAR]})
    assert (person.status_code, person.json()["code"]) == (403, "people_tags_disabled")
    unknown = await viewer.get(url, params={"sort": "name", "cursor": collection["id"]})
    assert (unknown.status_code, unknown.json()["code"]) == (422, "invalid_cursor")


async def test_pages_and_neighbors_follow_the_order(
    search_app: FastAPI,
    search_clients: ClientFactory,
    make_user: MakeUser,
    fake_provider: FakeProvider,
    owner_engine: AsyncEngine,
) -> None:
    """Pages of one file and the files before and after agree with every order, also with ties."""
    root, _editor, viewer, alpha = await alpha_team(search_clients, make_user)
    await add_library(search_app, root, alpha)
    url = f"orgs/{alpha}/assets"
    for sort, expected in ORDERS.items():
        assert await _pages(viewer, url, sort) == expected
        await _check_neighbors(viewer, url, sort)

    async with owner_engine.begin() as connection:
        await connection.execute(text("UPDATE assets SET name = 'same.jpg', captured_at = now()"))
    for sort in ORDERS:
        assert await _pages(viewer, url, sort) == ["same.jpg"] * 3
        await _check_neighbors(viewer, url, sort)


async def test_neighbors_stay_in_the_selection_and_out_of_restricted_collections(
    search_app: FastAPI,
    search_clients: ClientFactory,
    make_user: MakeUser,
    fake_provider: FakeProvider,
) -> None:
    """A selection skips other files, and a hidden file is never a neighbor."""
    root, editor, viewer, alpha = await alpha_team(search_clients, make_user)
    await add_library(search_app, root, alpha)
    ids = await asset_ids(root, alpha)
    url = f"orgs/{alpha}/assets"
    collection = (await editor.post(f"orgs/{alpha}/collections", json={"name": "Fair"})).json()
    base = f"orgs/{alpha}/collections/{collection['id']}"
    await editor.put(f"{base}/assets/{ids[BEACH]}")
    middle = (await viewer.get(f"{url}/{ids[WALK]}/neighbors")).json()
    assert middle == {"previous": None, "next": ids[BEACH]}
    chosen = {"collection_id": collection["id"]}
    alone = (await viewer.get(f"{url}/{ids[BEACH]}/neighbors", params=chosen)).json()
    assert alone == {"previous": None, "next": None}

    await root.put(f"{base}/access", json={"restricted": True, "group_ids": []})
    skipped = (await viewer.get(f"{url}/{ids[WALK]}/neighbors")).json()
    assert skipped == {"previous": None, "next": ids[CAR]}
    assert (await viewer.get(f"{url}/{ids[BEACH]}/neighbors")).status_code == 404
    cursor = await viewer.get(url, params={"sort": "name", "cursor": ids[BEACH]})
    assert (cursor.status_code, cursor.json()["code"]) == (422, "invalid_cursor")


async def _pages(client: AsyncClient, url: str, sort: str) -> list[str]:
    """Read a list one file at a time and return the names."""
    names: list[str] = []
    cursor: str | None = None
    while True:
        query: dict[str, Any] = {"sort": sort, "limit": 1} | ({"cursor": cursor} if cursor else {})
        page = (await client.get(url, params=query)).json()
        names += [item["name"] for item in page["items"]]
        cursor = page["next_cursor"]
        if cursor is None:
            return names


async def _check_neighbors(client: AsyncClient, url: str, sort: str) -> None:
    """Check that the neighbors of each file are the files beside it in the list."""
    items = (await client.get(url, params={"sort": sort})).json()["items"]
    ids = [None, *(item["id"] for item in items), None]
    for (previous, current), (_, following) in pairwise(pairwise(ids)):
        found = await client.get(f"{url}/{current}/neighbors", params={"sort": sort})
        assert found.json() == {"previous": previous, "next": following}
