from pathlib import Path

import pytest
from fastapi import FastAPI
from httpx import Response

from fake_ai import FakeProvider, scene
from integration.search_support import add_library, alpha_members, names, search
from integration.support import ClientFactory, MakeUser, create_org, run_jobs, upload_file
from media_files import jpeg

pytestmark = pytest.mark.respx(assert_all_called=False)

GOLD: tuple[tuple[str, str, list[str]], ...] = (
    ("car", "hybrid", ["IMG_0001.jpg"]),
    ("beach", "hybrid", ["beach-holiday.jpg"]),
    ("sandy waves", "hybrid", ["beach-holiday.jpg"]),
    ("red vehicle", "hybrid", ["IMG_0001.jpg"]),
    ("forest trail photos", "hybrid", ["morning-walk.jpg"]),
    ("photos from 2024", "filters", ["morning-walk.jpg", "beach-holiday.jpg"]),
    ("vertical photos", "filters", ["morning-walk.jpg"]),
    ("trees from 2023", "hybrid", []),
    ("xylophone", "hybrid", []),
    ("videos", "filters", []),
)


async def test_gold_queries_rank_the_expected_assets(
    search_app: FastAPI,
    search_clients: ClientFactory,
    make_user: MakeUser,
    fake_provider: FakeProvider,
) -> None:
    """Every gold query returns exactly its expected assets, in order, in the expected mode."""
    root, viewer, alpha = await alpha_members(search_clients, make_user)
    await add_library(search_app, root, alpha)
    for query, mode, expected in GOLD:
        result = await search(viewer, alpha, query)
        assert (names(result), result["mode"]) == (expected, mode), query

    beach = (await search(viewer, alpha, "beach"))["hits"][0]
    assert beach["matched_fields"] == ["name", "description", "semantic"]
    assert beach["summary"].startswith("Waves rolling onto a sandy beach")
    assert (beach["asset_id"], beach["segments"]) == (beach["asset"]["id"], [])
    vehicle = (await search(viewer, alpha, "red vehicle"))["hits"][0]
    assert vehicle["matched_fields"] == ["semantic"]
    parsed = await search(viewer, alpha, "show me vertical photos from 2024")
    assert (parsed["query"], parsed["parsed"]) == ("", ["captured", "orientation", "media"])
    assert parsed["filters"]["captured_from"] == "2024-01-01"


async def test_explicit_filters_win_and_parsing_can_be_disabled(
    search_app: FastAPI,
    search_clients: ClientFactory,
    make_user: MakeUser,
    fake_provider: FakeProvider,
) -> None:
    """Request filters replace parsed ones; without parsing the words stay search text."""
    root, viewer, alpha = await alpha_members(search_clients, make_user)
    await add_library(search_app, root, alpha)
    explicit = await search(
        viewer,
        alpha,
        "photos from 2024",
        filters={"captured_from": "2023-01-01", "captured_to": "2023-12-31"},
    )
    assert (names(explicit), explicit["parsed"]) == (["IMG_0001.jpg"], ["media"])
    assert names(await search(viewer, alpha, "beach from 2023")) == []
    literal = await search(viewer, alpha, "beach from 2023", parse_query=False)
    assert (literal["query"], literal["parsed"]) == ("beach from 2023", [])
    assert names(literal) == ["beach-holiday.jpg"]
    square = await search(viewer, alpha, "", filters={"orientation": "square"})
    assert names(square) == []
    refused = await viewer.post(
        f"orgs/{alpha}/search",
        json={"filters": {"captured_from": "2024-02-01", "captured_to": "2024-01-01"}},
    )
    assert refused.status_code == 422


async def test_cursor_pages_through_results_of_one_search(
    search_app: FastAPI,
    search_clients: ClientFactory,
    make_user: MakeUser,
    fake_provider: FakeProvider,
) -> None:
    """A cursor continues the same search and is refused for another one."""
    root, viewer, alpha = await alpha_members(search_clients, make_user)
    await add_library(search_app, root, alpha)
    first = await search(viewer, alpha, "photos", limit=2)
    assert names(first) == ["morning-walk.jpg", "beach-holiday.jpg"]
    second = await search(viewer, alpha, "photos", limit=2, cursor=first["next_cursor"])
    assert (names(second), second["next_cursor"]) == (["IMG_0001.jpg"], None)
    other = await viewer.post(
        f"orgs/{alpha}/search", json={"query": "videos", "cursor": first["next_cursor"]}
    )
    assert (other.status_code, other.json()["code"]) == (422, "invalid_cursor")


async def test_search_shows_only_assets_the_member_may_see(
    search_app: FastAPI,
    search_clients: ClientFactory,
    make_user: MakeUser,
    fake_provider: FakeProvider,
    media_root: Path,
) -> None:
    """Restricted sources and other organizations never appear, not even in counts or pages."""
    root, viewer, alpha = await alpha_members(search_clients, make_user)
    folder = media_root / "private"
    folder.mkdir()
    (folder / "garage.jpg").write_bytes(jpeg(scene("red")))
    source = await root.post(
        f"orgs/{alpha}/sources",
        json={"kind": "local", "name": "Vault", "root_id": "media", "access": "restricted"},
    )
    assert source.status_code == 201, source.text
    await upload_file(root, alpha, "street.jpg", jpeg(scene("red")), key="acl-key-0001")
    beta = await create_org(root, "beta")
    await upload_file(root, beta, "beta-car.jpg", jpeg(scene("red")), key="acl-key-0002")
    await run_jobs(search_app)

    assert names(await search(viewer, alpha, "car")) == ["street.jpg"]
    assert names(await search(viewer, alpha, "")) == ["street.jpg"]
    assert names(await search(viewer, alpha, "private")) == []
    admin = await search(root, alpha, "car")
    assert sorted(names(admin)) == ["garage.jpg", "street.jpg"]
    folder_hit = (await search(root, alpha, "private"))["hits"]
    assert [(hit["asset"]["name"], hit["matched_fields"]) for hit in folder_hit] == [
        ("garage.jpg", ["folder"])
    ]
    vault = source.json()["id"]
    one_source = await search(root, alpha, "car", filters={"source_ids": [vault]})
    assert names(one_source) == ["garage.jpg"]
    assert names(await search(viewer, alpha, "car", filters={"source_ids": [vault]})) == []
    assert names(await search(root, beta, "car")) == ["beta-car.jpg"]
    outsider = await viewer.post(f"orgs/{beta}/search", json={"query": "car"})
    assert outsider.status_code == 404


async def test_provider_failure_degrades_to_keyword_search(
    search_app: FastAPI,
    search_clients: ClientFactory,
    make_user: MakeUser,
    fake_provider: FakeProvider,
) -> None:
    """Without query vectors the search still answers from words; vectors are cached."""
    root, viewer, alpha = await alpha_members(search_clients, make_user)
    await add_library(search_app, root, alpha)
    features = (await viewer.get(f"orgs/{alpha}/search/features")).json()
    assert features == {"semantic": True, "matching": True, "assistant": True}
    calls = fake_provider.embeddings.call_count
    await search(viewer, alpha, "car")
    await search(root, alpha, "car")
    assert fake_provider.embeddings.call_count == calls + 1

    fake_provider.embeddings.mock(return_value=Response(400, json={"error": {"message": "no"}}))
    keyword = await search(viewer, alpha, "sandy beach")
    assert (keyword["mode"], names(keyword)) == ("keyword", ["beach-holiday.jpg"])
    assert keyword["hits"][0]["matched_fields"] == ["name", "description"]
    assert names(await search(viewer, alpha, "red vehicle")) == ["IMG_0001.jpg"]
    assert names(await search(viewer, alpha, "unknown xylophone")) == []


async def test_some_words_match_when_no_asset_has_all_of_them(
    search_app: FastAPI,
    search_clients: ClientFactory,
    make_user: MakeUser,
    fake_provider: FakeProvider,
) -> None:
    """More and rarer words rank higher; exclusions, phrases and filters still apply."""
    root, viewer, alpha = await alpha_members(search_clients, make_user)
    await add_library(search_app, root, alpha)
    for index, color in enumerate(("red", "blue"), start=10):
        data = jpeg(scene(color, 240, 320))
        await upload_file(root, alpha, f"cover-{color}.jpg", data, key=f"cover-{index:04d}")
    await run_jobs(search_app)
    fake_provider.embeddings.mock(return_value=Response(400, json={"error": {"message": "no"}}))

    story = await search(viewer, alpha, "cover imatge in 9:16 about waves")
    assert (story["mode"], story["query"]) == ("keyword", "cover imatge about waves")
    assert story["filters"]["orientation"] == "portrait"
    assert names(story) == ["cover-blue.jpg", "cover-red.jpg"]
    assert story["hits"][0]["matched_fields"] == ["name", "description"]
    rare = names(await search(viewer, alpha, "cover trees imatge"))
    assert (rare[0], sorted(rare[1:])) == ("morning-walk.jpg", ["cover-blue.jpg", "cover-red.jpg"])
    assert names(await search(viewer, alpha, "cover waves")) == ["cover-blue.jpg"]
    assert names(await search(viewer, alpha, "cover imatge -waves")) == ["cover-red.jpg"]
    assert names(await search(viewer, alpha, '"waves cover" imatge')) == []
