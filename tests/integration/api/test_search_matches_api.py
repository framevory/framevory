import json
from dataclasses import replace
from pathlib import Path
from typing import Any, cast

import pytest
from fastapi import FastAPI
from httpx import AsyncClient, Response

from fake_ai import FakeProvider, scene
from framevory.config.schema import MatchingConfig
from framevory.search.matching import SearchMatcher
from framevory.search.settings import SearchSettingsLoader
from framevory_api.services import Services
from integration.search_support import LIBRARY, add_library, alpha_members, names, search
from integration.support import ClientFactory, MakeUser, run_jobs, sign_in, upload_file
from media_files import jpeg

pytestmark = pytest.mark.respx(assert_all_called=False)


async def _matches(client: AsyncClient, org_id: str, query: str, **body: Any) -> dict[str, Any]:
    """Compare a search with the descriptions and return the decoded response."""
    response = await client.post(f"orgs/{org_id}/search/matches", json={"query": query, **body})
    assert response.status_code == 200, response.text
    result: dict[str, Any] = response.json()
    return result


def _rated(result: dict[str, Any]) -> list[tuple[str, int]]:
    """Return the name and the percentage of each match."""
    return [(match["hit"]["asset"]["name"], match["percent"]) for match in result["matches"]]


def _compare_files(app: FastAPI, count: int) -> None:
    """Let the model compare fewer files than an admin can select."""
    services = cast("Services", app.state.services)
    config = services.config.search.model_copy(
        update={"matching": MatchingConfig.model_construct(max_candidates=count)}
    )
    matcher = SearchMatcher(
        config,
        "English",
        services.session_factory,
        services.ai.gateway,
        services.redis,
        services.search,
        SearchSettingsLoader(config, editable=False),
    )
    app.state.services = replace(services, matcher=matcher)


async def test_matches_have_a_percentage_and_leave_out_the_rest(
    search_app: FastAPI,
    search_clients: ClientFactory,
    make_user: MakeUser,
    fake_provider: FakeProvider,
) -> None:
    """A small selection is compared completely; equal searches use one provider answer."""
    root, viewer, alpha = await alpha_members(search_clients, make_user)
    await add_library(search_app, root, alpha)
    for color in ("red", "blue"):
        data = jpeg(scene(color, 240, 320))
        await upload_file(root, alpha, f"cover-{color}.jpg", data, key=f"cover-{color}-0001")
    await run_jobs(search_app)
    fake_provider.embeddings.mock(return_value=Response(400, json={"error": {"message": "no"}}))

    found = await _matches(viewer, alpha, "cover imatge in 9:16 of waves")
    assert _rated(found) == [("cover-blue.jpg", 67)]
    assert set(found["matches"][0]["reason"].split()) == {"cover", "waves"}
    assert (len(found["compared"]), found["complete"]) == (3, True)
    prompt = fake_provider.requests("assistant")[-1]["messages"][-1]["content"]
    assert "vertical, 240x320" in prompt
    assert not any(asset_id in prompt for asset_id in found["compared"])

    calls = fake_provider.chat.call_count
    assert _rated(await _matches(root, alpha, "cover imatge in 9:16 of waves")) == _rated(found)
    assert fake_provider.chat.call_count == calls
    assert _rated(await _matches(viewer, alpha, "xylophone")) == []


async def test_large_selections_use_related_words(
    search_app: FastAPI,
    search_clients: ClientFactory,
    make_user: MakeUser,
    fake_provider: FakeProvider,
) -> None:
    """The model translates the search first, and compares only the nearest candidates."""
    root, viewer, alpha = await alpha_members(search_clients, make_user)
    await add_library(search_app, root, alpha)
    fake_provider.embeddings.mock(return_value=Response(400, json={"error": {"message": "no"}}))
    _compare_files(search_app, 2)
    fake_provider.matcher.words = ["beach"]

    assert names(await search(viewer, alpha, "platja")) == []
    found = await _matches(viewer, alpha, "platja")
    assert _rated(found) == [("beach-holiday.jpg", 100)]
    assert (len(found["compared"]), found["complete"]) == (1, False)


async def test_many_files_are_compared_in_batches(
    search_app: FastAPI,
    search_clients: ClientFactory,
    make_user: MakeUser,
    fake_provider: FakeProvider,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Each batch has its own numbers, and the results come back as one list."""
    root, viewer, alpha = await alpha_members(search_clients, make_user)
    await add_library(search_app, root, alpha)
    monkeypatch.setattr("framevory.search.matching.BATCH_FILES", 2)
    calls = fake_provider.chat.call_count
    found = await _matches(viewer, alpha, "description")
    assert fake_provider.chat.call_count == calls + 2
    assert sorted(_rated(found)) == sorted((name, 100) for name, *_ in LIBRARY)
    assert (len(found["compared"]), found["complete"]) == (3, True)


async def test_matches_never_show_hidden_assets(
    search_app: FastAPI,
    search_clients: ClientFactory,
    make_user: MakeUser,
    fake_provider: FakeProvider,
    media_root: Path,
) -> None:
    """The model gets only assets that the member may see; other organizations get not found."""
    root, viewer, alpha = await alpha_members(search_clients, make_user)
    (media_root / "garage.jpg").write_bytes(jpeg(scene("red")))
    source = await root.post(
        f"orgs/{alpha}/sources",
        json={"kind": "local", "name": "Vault", "root_id": "media", "access": "restricted"},
    )
    assert source.status_code == 201, source.text
    await upload_file(root, alpha, "street.jpg", jpeg(scene("red")), key="street-key-001")
    await run_jobs(search_app)

    assert _rated(await _matches(viewer, alpha, "sports car")) == [("street.jpg", 100)]
    assert "garage.jpg" not in fake_provider.requests("assistant")[-1]["messages"][-1]["content"]
    assert len(_rated(await _matches(root, alpha, "sports car"))) == 2

    await make_user("stranger@example.com")
    stranger = search_clients()
    await sign_in(stranger, "stranger@example.com")
    refused = await stranger.post(f"orgs/{alpha}/search/matches", json={"query": "car"})
    assert refused.status_code == 404
    anonymous = await search_clients().post(f"orgs/{alpha}/search/matches", json={"query": "car"})
    assert anonymous.status_code == 401
    unprotected = await viewer.post(
        f"orgs/{alpha}/search/matches", json={"query": "car"}, headers={"X-CSRF-Token": "wrong"}
    )
    assert (unprotected.status_code, unprotected.json()["code"]) == (403, "csrf_failed")


async def test_unusable_answers_become_an_error(
    search_app: FastAPI,
    search_clients: ClientFactory,
    make_user: MakeUser,
    fake_provider: FakeProvider,
) -> None:
    """Invented numbers and low percentages are dropped; invalid answers become an error."""
    root, viewer, alpha = await alpha_members(search_clients, make_user)
    await add_library(search_app, root, alpha)
    rated = [
        {"n": number, "percent": percent} for number, percent in ((99, 100), (0, 100), (1, 12))
    ]
    fake_provider.matcher.reply = json.dumps({"matches": rated})
    assert _rated(await _matches(viewer, alpha, "car")) == []
    fake_provider.matcher.reply = "I like cars."
    path = f"orgs/{alpha}/search/matches"
    refused = await viewer.post(path, json={"query": "fast car"})
    assert (refused.status_code, refused.json()["code"]) == (502, "ai_invalid_output")
