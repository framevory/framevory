from collections.abc import AsyncIterator
from contextlib import AsyncExitStack
from pathlib import Path
from typing import Any

import pytest
import pytest_asyncio
import respx
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient, Response
from redis.asyncio import Redis

from fake_ai import embeddings_reply, scene, vision_reply
from framevory.config.schema import AiConfig, FramevoryConfig, LocalRootConfig
from framevory.config.secrets import SecretResolver
from framevory_api.app import create_app
from integration.support import (
    ClientFactory,
    MakeUser,
    create_org,
    invite_and_join,
    run_jobs,
    sign_in,
    upload_file,
)
from media_files import jpeg

pytestmark = pytest.mark.respx(assert_all_called=False)

OPENAI = "https://api.openai.com/v1"
AI_SETTINGS: dict[str, Any] = {
    "mode": "external",
    "tasks": {
        "vision": {"provider": "openai", "model": "vision-model", "secret_ref": "ai_test"},
        "embedding": {
            "provider": "openai",
            "model": "embed-model",
            "secret_ref": "ai_test",
            "profile": "words-v1",
            "dimensions": 256,
        },
    },
}
LIBRARY = (
    ("IMG_0001.jpg", "red", (320, 240), "2023:05:10 09:00:00"),
    ("beach-holiday.jpg", "blue", (320, 240), "2024:07:15 12:00:00"),
    ("morning-walk.jpg", "green", (240, 320), "2024:10:01 08:00:00"),
)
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


@pytest_asyncio.fixture
async def search_app(
    config: FramevoryConfig,
    secrets: SecretResolver,
    migrated: None,
    redis: Redis,
    media_root: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> AsyncIterator[FastAPI]:
    """Run the API with hosted AI defaults, a low similarity floor and a local root for alpha."""
    monkeypatch.setenv("FRAMEVORY_SECRET_AI_TEST", "instance-key")
    storage = config.storage.model_copy(
        update={
            "local_roots": (
                LocalRootConfig(
                    id="media", display_name="Media", path=str(media_root), organizations=("alpha",)
                ),
            ),
        }
    )
    search = config.search.model_copy(update={"min_similarity": 0.2})
    ai = AiConfig.model_validate(AI_SETTINGS)
    app = create_app(
        config.model_copy(update={"storage": storage, "ai": ai, "search": search}), secrets
    )
    async with app.router.lifespan_context(app):
        yield app


@pytest_asyncio.fixture
async def clients(search_app: FastAPI) -> AsyncIterator[ClientFactory]:
    """Create browser-like clients of the search test application."""
    async with AsyncExitStack() as stack:

        def factory() -> AsyncClient:
            client = AsyncClient(
                transport=ASGITransport(app=search_app), base_url="http://testserver/api/v1/"
            )
            stack.push_async_callback(client.aclose)
            return client

        yield factory


class Provider:
    """The mocked hosted provider that describes scenes and embeds bags of words."""

    def __init__(self, mock: respx.MockRouter) -> None:
        self.chat = mock.post(f"{OPENAI}/chat/completions").mock(side_effect=vision_reply)
        self.embeddings = mock.post(f"{OPENAI}/embeddings").mock(side_effect=embeddings_reply)


@pytest.fixture
def provider(respx_mock: respx.MockRouter) -> Provider:
    """Mock the hosted provider; any other outgoing request fails the test."""
    return Provider(respx_mock)


async def _signed_in(clients: ClientFactory, make_user: MakeUser, email: str) -> AsyncClient:
    """Create a user and return a signed-in client."""
    await make_user(email)
    client = clients()
    await sign_in(client, email)
    return client


async def _alpha(
    clients: ClientFactory, make_user: MakeUser
) -> tuple[AsyncClient, AsyncClient, str]:
    """Return alpha's admin, a viewer and alpha's id."""
    await make_user("root@example.com", admin=True)
    root = clients()
    await sign_in(root, "root@example.com")
    alpha = await create_org(root, "alpha")
    viewer = await _signed_in(clients, make_user, "viewer@example.com")
    await invite_and_join(root, viewer, alpha, "viewer@example.com", "viewer")
    return root, viewer, alpha


async def _library(app: FastAPI, client: AsyncClient, org_id: str) -> None:
    """Upload the three scene pictures and index them."""
    for index, (name, color, size, taken) in enumerate(LIBRARY):
        await upload_file(
            client, org_id, name, jpeg(scene(color, *size), taken=taken), key=f"gold-{index:04d}"
        )
    await run_jobs(app)


async def _search(client: AsyncClient, org_id: str, query: str, **body: Any) -> dict[str, Any]:
    """Search and return the decoded response."""
    response = await client.post(f"orgs/{org_id}/search", json={"query": query, **body})
    assert response.status_code == 200, response.text
    result: dict[str, Any] = response.json()
    return result


def _names(result: dict[str, Any]) -> list[str]:
    """Return the asset names of a result in rank order."""
    return [hit["asset"]["name"] for hit in result["hits"]]


async def test_gold_queries_rank_the_expected_assets(
    search_app: FastAPI, clients: ClientFactory, make_user: MakeUser, provider: Provider
) -> None:
    """Every gold query returns exactly its expected assets, in order, in the expected mode."""
    root, viewer, alpha = await _alpha(clients, make_user)
    await _library(search_app, root, alpha)
    for query, mode, expected in GOLD:
        result = await _search(viewer, alpha, query)
        assert (_names(result), result["mode"]) == (expected, mode), query

    beach = (await _search(viewer, alpha, "beach"))["hits"][0]
    assert beach["matched_fields"] == ["name", "description", "semantic"]
    assert beach["summary"].startswith("Waves rolling onto a sandy beach")
    assert (beach["asset_id"], beach["segment_id"], beach["start_ms"]) == (
        beach["asset"]["id"],
        None,
        None,
    )
    vehicle = (await _search(viewer, alpha, "red vehicle"))["hits"][0]
    assert vehicle["matched_fields"] == ["semantic"]
    parsed = await _search(viewer, alpha, "show me vertical photos from 2024")
    assert (parsed["query"], parsed["parsed"]) == ("", ["captured", "orientation", "media"])
    assert parsed["filters"]["captured_from"] == "2024-01-01"


async def test_explicit_filters_win_and_parsing_can_be_disabled(
    search_app: FastAPI, clients: ClientFactory, make_user: MakeUser, provider: Provider
) -> None:
    """Request filters replace parsed ones; without parsing the words stay search text."""
    root, viewer, alpha = await _alpha(clients, make_user)
    await _library(search_app, root, alpha)
    explicit = await _search(
        viewer,
        alpha,
        "photos from 2024",
        filters={"captured_from": "2023-01-01", "captured_to": "2023-12-31"},
    )
    assert (_names(explicit), explicit["parsed"]) == (["IMG_0001.jpg"], ["media"])
    assert _names(await _search(viewer, alpha, "beach from 2023")) == []
    literal = await _search(viewer, alpha, "beach from 2023", parse_query=False)
    assert (literal["query"], literal["parsed"]) == ("beach from 2023", [])
    assert _names(literal) == ["beach-holiday.jpg"]
    square = await _search(viewer, alpha, "", filters={"orientation": "square"})
    assert _names(square) == []
    refused = await viewer.post(
        f"orgs/{alpha}/search",
        json={"filters": {"captured_from": "2024-02-01", "captured_to": "2024-01-01"}},
    )
    assert refused.status_code == 422


async def test_cursor_pages_through_results_of_one_search(
    search_app: FastAPI, clients: ClientFactory, make_user: MakeUser, provider: Provider
) -> None:
    """A cursor continues the same search and is refused for another one."""
    root, viewer, alpha = await _alpha(clients, make_user)
    await _library(search_app, root, alpha)
    first = await _search(viewer, alpha, "photos", limit=2)
    assert _names(first) == ["morning-walk.jpg", "beach-holiday.jpg"]
    second = await _search(viewer, alpha, "photos", limit=2, cursor=first["next_cursor"])
    assert (_names(second), second["next_cursor"]) == (["IMG_0001.jpg"], None)
    other = await viewer.post(
        f"orgs/{alpha}/search", json={"query": "videos", "cursor": first["next_cursor"]}
    )
    assert (other.status_code, other.json()["code"]) == (422, "invalid_cursor")


async def test_search_shows_only_assets_the_member_may_see(
    search_app: FastAPI,
    clients: ClientFactory,
    make_user: MakeUser,
    provider: Provider,
    media_root: Path,
) -> None:
    """Restricted sources and other organizations never appear, not even in counts or pages."""
    root, viewer, alpha = await _alpha(clients, make_user)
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

    assert _names(await _search(viewer, alpha, "car")) == ["street.jpg"]
    assert _names(await _search(viewer, alpha, "")) == ["street.jpg"]
    assert _names(await _search(viewer, alpha, "private")) == []
    admin = await _search(root, alpha, "car")
    assert sorted(_names(admin)) == ["garage.jpg", "street.jpg"]
    folder_hit = (await _search(root, alpha, "private"))["hits"]
    assert [(hit["asset"]["name"], hit["matched_fields"]) for hit in folder_hit] == [
        ("garage.jpg", ["folder"])
    ]
    vault = source.json()["id"]
    one_source = await _search(root, alpha, "car", filters={"source_ids": [vault]})
    assert _names(one_source) == ["garage.jpg"]
    assert _names(await _search(viewer, alpha, "car", filters={"source_ids": [vault]})) == []
    assert _names(await _search(root, beta, "car")) == ["beta-car.jpg"]
    outsider = await viewer.post(f"orgs/{beta}/search", json={"query": "car"})
    assert outsider.status_code == 404


async def test_provider_failure_degrades_to_keyword_search(
    search_app: FastAPI, clients: ClientFactory, make_user: MakeUser, provider: Provider
) -> None:
    """Without query vectors the search still answers from words; vectors are cached."""
    root, viewer, alpha = await _alpha(clients, make_user)
    await _library(search_app, root, alpha)
    features = (await viewer.get(f"orgs/{alpha}/search/features")).json()
    assert features == {"semantic": True, "assistant": False}
    calls = provider.embeddings.call_count
    await _search(viewer, alpha, "car")
    await _search(root, alpha, "car")
    assert provider.embeddings.call_count == calls + 1

    provider.embeddings.mock(return_value=Response(400, json={"error": {"message": "no"}}))
    keyword = await _search(viewer, alpha, "sandy beach")
    assert (keyword["mode"], _names(keyword)) == ("keyword", ["beach-holiday.jpg"])
    assert keyword["hits"][0]["matched_fields"] == ["name", "description"]
    assert _names(await _search(viewer, alpha, "red vehicle")) == []
