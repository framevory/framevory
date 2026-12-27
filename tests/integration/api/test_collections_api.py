import pytest
from fastapi import FastAPI
from httpx import AsyncClient

from fake_ai import FakeProvider
from integration.search_support import add_library, alpha_team, asset_ids, names, search
from integration.support import ClientFactory, MakeUser, create_org

pytestmark = pytest.mark.respx(assert_all_called=False)

CAR, BEACH, WALK = "IMG_0001.jpg", "beach-holiday.jpg", "morning-walk.jpg"


async def _collection(client: AsyncClient, org_id: str, name: str) -> str:
    """Create a collection and return its id."""
    response = await client.post(f"orgs/{org_id}/collections", json={"name": name})
    assert response.status_code == 201, response.text
    return str(response.json()["id"])


async def _seen(client: AsyncClient, org_id: str) -> set[str]:
    """Return the names of the assets that the library shows to a client."""
    return set(await asset_ids(client, org_id))


async def test_editors_build_collections_and_viewers_only_read(
    search_app: FastAPI,
    search_clients: ClientFactory,
    make_user: MakeUser,
    fake_provider: FakeProvider,
) -> None:
    """Editors create and fill collections; viewers see counts but cannot change anything."""
    root, editor, viewer, alpha = await alpha_team(search_clients, make_user)
    await add_library(search_app, root, alpha)
    ids = await asset_ids(root, alpha)
    refused = await viewer.post(f"orgs/{alpha}/collections", json={"name": "Mine"})
    assert (refused.status_code, refused.json()["code"]) == (403, "forbidden")

    fair = await _collection(editor, alpha, "Trade fair")
    duplicate = await editor.post(f"orgs/{alpha}/collections", json={"name": " Trade fair "})
    assert (duplicate.status_code, duplicate.json()["code"]) == (409, "collection_name_taken")
    for name in (CAR, BEACH):
        added = await editor.put(f"orgs/{alpha}/collections/{fair}/assets/{ids[name]}")
        assert added.status_code == 204, added.text
    again = await editor.put(f"orgs/{alpha}/collections/{fair}/assets/{ids[CAR]}")
    assert again.status_code == 204

    listed = (await viewer.get(f"orgs/{alpha}/collections")).json()
    assert [(item["name"], item["asset_count"], item["can_manage"]) for item in listed] == [
        ("Trade fair", 2, False)
    ]
    newest = sorted((ids[CAR], ids[BEACH]), reverse=True)
    assert [url.split("?")[0].split("/")[-2] for url in listed[0]["cover_urls"]] == newest
    contents = (await viewer.get(f"orgs/{alpha}/collections/{fair}/assets")).json()
    assert {item["name"] for item in contents["items"]} == {CAR, BEACH}
    assert (
        await viewer.put(f"orgs/{alpha}/collections/{fair}/assets/{ids[WALK]}")
    ).status_code == 403
    assert (
        await viewer.patch(f"orgs/{alpha}/collections/{fair}", json={"name": "X"})
    ).status_code == 403

    renamed = await root.patch(f"orgs/{alpha}/collections/{fair}", json={"description": "Booth"})
    assert renamed.json()["description"] == "Booth"
    detail = (await viewer.get(f"orgs/{alpha}/assets/{ids[CAR]}")).json()
    assert [item["name"] for item in detail["collections"]] == ["Trade fair"]
    filtered = await search(viewer, alpha, "", filters={"collection_id": fair})
    assert set(names(filtered)) == {CAR, BEACH}

    removed = await editor.delete(f"orgs/{alpha}/collections/{fair}/assets/{ids[CAR]}")
    assert removed.status_code == 204
    missing = await editor.delete(f"orgs/{alpha}/collections/{fair}/assets/{ids[CAR]}")
    assert missing.status_code == 404
    deleted = await editor.delete(f"orgs/{alpha}/collections/{fair}")
    assert deleted.status_code == 204
    assert await _seen(viewer, alpha) == {CAR, BEACH, WALK}


async def test_restricted_collections_hide_their_assets_everywhere(
    search_app: FastAPI,
    search_clients: ClientFactory,
    make_user: MakeUser,
    fake_provider: FakeProvider,
) -> None:
    """A restricted collection denies its assets to members outside its groups; deny wins."""
    root, editor, viewer, alpha = await alpha_team(search_clients, make_user)
    await add_library(search_app, root, alpha)
    ids = await asset_ids(root, alpha)
    secret = await _collection(editor, alpha, "Launch")
    open_one = await _collection(editor, alpha, "Everything")
    await editor.put(f"orgs/{alpha}/collections/{secret}/assets/{ids[BEACH]}")
    await editor.put(f"orgs/{alpha}/collections/{open_one}/assets/{ids[BEACH]}")

    refused = await editor.put(
        f"orgs/{alpha}/collections/{secret}/access", json={"restricted": True, "group_ids": []}
    )
    assert refused.status_code == 403
    invalid = await root.put(
        f"orgs/{alpha}/collections/{secret}/access",
        json={"restricted": False, "group_ids": [ids[CAR]]},
    )
    assert invalid.status_code == 422
    restricted = await root.put(
        f"orgs/{alpha}/collections/{secret}/access", json={"restricted": True, "group_ids": []}
    )
    assert restricted.json() == {"restricted": True, "group_ids": []}

    for member in (viewer, editor):
        assert await _seen(member, alpha) == {CAR, WALK}
        assert (await member.get(f"orgs/{alpha}/assets/{ids[BEACH]}")).status_code == 404
        thumbnail = await member.get(f"orgs/{alpha}/assets/{ids[BEACH]}/thumbnail")
        assert thumbnail.status_code == 404
        assert names(await search(member, alpha, "beach")) == []
        assert (await member.get(f"orgs/{alpha}/collections/{secret}")).status_code == 404
        listed = (await member.get(f"orgs/{alpha}/collections")).json()
        assert [(item["name"], item["asset_count"]) for item in listed] == [("Everything", 0)]
        favorite = await member.put(f"orgs/{alpha}/favorites/{ids[BEACH]}")
        assert favorite.status_code == 404
    assert await _seen(root, alpha) == {CAR, BEACH, WALK}

    group = await root.post(f"orgs/{alpha}/groups", json={"name": "Launch team"})
    group_id = group.json()["id"]
    me = (await viewer.get("me")).json()
    await root.put(f"orgs/{alpha}/groups/{group_id}/members/{me['id']}")
    granted = await root.put(
        f"orgs/{alpha}/collections/{secret}/access",
        json={"restricted": True, "group_ids": [group_id]},
    )
    assert granted.json()["group_ids"] == [group_id]
    assert await _seen(viewer, alpha) == {CAR, BEACH, WALK}
    assert names(await search(viewer, alpha, "beach")) == [BEACH]
    assert await _seen(editor, alpha) == {CAR, WALK}

    opened = await root.put(
        f"orgs/{alpha}/collections/{secret}/access", json={"restricted": False, "group_ids": []}
    )
    assert opened.status_code == 200
    assert await _seen(editor, alpha) == {CAR, BEACH, WALK}


async def test_collections_stay_inside_their_organization(
    search_app: FastAPI,
    search_clients: ClientFactory,
    make_user: MakeUser,
    fake_provider: FakeProvider,
) -> None:
    """Another organization cannot read, fill or restrict a collection by its id."""
    root, editor, _viewer, alpha = await alpha_team(search_clients, make_user)
    await add_library(search_app, root, alpha)
    ids = await asset_ids(root, alpha)
    fair = await _collection(editor, alpha, "Trade fair")
    beta = await create_org(root, "beta")
    theirs = await _collection(root, beta, "Theirs")
    assert (await root.get(f"orgs/{beta}/collections/{fair}")).status_code == 404
    assert (
        await root.put(f"orgs/{beta}/collections/{theirs}/assets/{ids[CAR]}")
    ).status_code == 404
    assert (
        await root.put(f"orgs/{alpha}/collections/{theirs}/assets/{ids[CAR]}")
    ).status_code == 404
    assert (await editor.get(f"orgs/{beta}/collections")).status_code == 404


async def test_each_collection_has_a_color_that_its_files_show(
    search_app: FastAPI,
    search_clients: ClientFactory,
    make_user: MakeUser,
    fake_provider: FakeProvider,
) -> None:
    """A new collection gets the least used color; files show the collections one may see."""
    root, editor, viewer, alpha = await alpha_team(search_clients, make_user)
    await add_library(search_app, root, alpha)
    ids = await asset_ids(root, alpha)
    url = f"orgs/{alpha}/collections"
    first = (await editor.post(url, json={"name": "Fair", "color": "clay"})).json()
    second = (await editor.post(url, json={"name": "Press"})).json()
    third = (await editor.post(url, json={"name": "Shop"})).json()
    assert [item["color"] for item in (first, second, third)] == ["clay", "blue", "teal"]
    changed = await editor.patch(f"{url}/{third['id']}", json={"color": "pink"})
    assert (changed.json()["name"], changed.json()["color"]) == ("Shop", "pink")
    unknown = await editor.patch(f"{url}/{third['id']}", json={"color": "red"})
    assert unknown.status_code == 422

    for collection in (first, second):
        await editor.put(f"{url}/{collection['id']}/assets/{ids[CAR]}")
    fair = {"id": first["id"], "name": "Fair", "color": "clay"}
    press = {"id": second["id"], "name": "Press", "color": "blue"}
    assert await _marks(viewer, alpha, CAR) == [fair, press]
    assert await _marks(viewer, alpha, BEACH) == []
    detail = (await viewer.get(f"orgs/{alpha}/assets/{ids[CAR]}")).json()
    assert detail["collections"] == [fair, press]
    hits = await search(viewer, alpha, "", filters={"collection_id": first["id"]})
    assert hits["hits"][0]["asset"]["collections"] == [fair, press]

    group = (await root.post(f"orgs/{alpha}/groups", json={"name": "Press team"})).json()
    me = (await viewer.get("me")).json()
    await root.put(f"orgs/{alpha}/groups/{group['id']}/members/{me['id']}")
    access = {"restricted": True, "group_ids": [group["id"]]}
    await root.put(f"{url}/{second['id']}/access", json=access)
    assert await _marks(viewer, alpha, CAR) == [fair, press]
    assert await _marks(editor, alpha, CAR) is None


async def _marks(client: AsyncClient, org_id: str, name: str) -> list[dict[str, str]] | None:
    """Return the collections that the library shows for a file, if it shows the file."""
    page = (await client.get(f"orgs/{org_id}/assets")).json()
    return next((item["collections"] for item in page["items"] if item["name"] == name), None)
