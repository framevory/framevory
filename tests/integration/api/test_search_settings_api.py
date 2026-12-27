from typing import Any, cast

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import text

from fake_ai import FakeProvider
from framevory_api.services import Services
from integration.search_support import (
    SEARCH_AI_SETTINGS,
    add_library,
    alpha_members,
    names,
    search,
)
from integration.support import ClientFactory, MakeUser

pytestmark = pytest.mark.respx(assert_all_called=False)

VISION_ONLY = {"mode": "external", "tasks": {"vision": SEARCH_AI_SETTINGS["tasks"]["vision"]}}


async def _select(client: AsyncClient, method: str, files: int = 30) -> dict[str, Any]:
    """Select a search method and return the settings."""
    response = await client.put("admin/search", json={"method": method, "compared_files": files})
    assert response.status_code == 200, response.text
    result: dict[str, Any] = response.json()
    return result


async def _features(client: AsyncClient, org_id: str) -> tuple[bool, bool, bool]:
    """Return whether search by meaning, the comparison and the assistant are available."""
    found = (await client.get(f"orgs/{org_id}/search/features")).json()
    return found["semantic"], found["matching"], found["assistant"]


async def test_each_method_uses_only_its_models(
    search_app: FastAPI,
    search_clients: ClientFactory,
    make_user: MakeUser,
    fake_provider: FakeProvider,
) -> None:
    """A change works at once for every member, and the file applies again after a removal."""
    root, viewer, alpha = await alpha_members(search_clients, make_user)
    await add_library(search_app, root, alpha)
    settings = (await root.get("admin/search")).json()
    assert settings == {
        "editable": True,
        "origin": "config",
        "method": "combined",
        "compared_files": 30,
        "embeddings_ready": True,
        "ai_ready": True,
        "largest_library": 3,
    }
    assert await _features(viewer, alpha) == (True, True, True)
    matches = f"orgs/{alpha}/search/matches"

    chosen = await _select(root, "ai", 60)
    assert (chosen["method"], chosen["compared_files"], chosen["origin"]) == ("ai", 60, "database")
    vectors = fake_provider.embeddings.call_count
    found = await search(viewer, alpha, "sports car")
    assert (names(found), found["mode"]) == (["IMG_0001.jpg"], "keyword")
    compared = await viewer.post(matches, json={"query": "sports car"})
    assert compared.status_code == 200, compared.text
    assert fake_provider.embeddings.call_count == vectors
    assert await _features(viewer, alpha) == (False, True, True)

    await _select(root, "embeddings")
    calls = fake_provider.chat.call_count
    assert (await search(viewer, alpha, "sports car"))["mode"] == "hybrid"
    refused = await viewer.post(matches, json={"query": "sports car"})
    assert (refused.status_code, refused.json()["code"]) == (409, "ai_not_configured")
    assert fake_provider.chat.call_count == calls
    assert await _features(viewer, alpha) == (True, False, True)

    assert (await root.delete("admin/search")).status_code == 204
    assert (await root.delete("admin/search")).status_code == 404
    assert (await root.get("admin/search")).json() == settings


async def test_the_number_of_files_has_limits(
    search_clients: ClientFactory, make_user: MakeUser
) -> None:
    """An admin selects from 5 to 200 files."""
    root, _, _ = await alpha_members(search_clients, make_user)
    for files in (4, 201):
        body = {"method": "combined", "compared_files": files}
        assert (await root.put("admin/search", json=body)).status_code == 422
    assert (await _select(root, "combined", 200))["compared_files"] == 200


@pytest.mark.parametrize("ai_settings", [VISION_ONLY])
async def test_a_method_needs_its_model(search_clients: ClientFactory, make_user: MakeUser) -> None:
    """A method with one model is refused without it; the combined method uses what exists."""
    root, _, _ = await alpha_members(search_clients, make_user)
    for method in ("embeddings", "ai"):
        body = {"method": method, "compared_files": 30}
        refused = await root.put("admin/search", json=body)
        assert (refused.status_code, refused.json()["code"]) == (409, "search_model_missing")
    settings = await _select(root, "combined")
    assert (settings["embeddings_ready"], settings["ai_ready"]) == (False, False)


@pytest.mark.parametrize("ai_settings", [{**SEARCH_AI_SETTINGS, "editable": False}])
async def test_the_file_can_lock_the_search_settings(
    search_clients: ClientFactory, make_user: MakeUser
) -> None:
    """The lock of the AI settings also locks the search method."""
    root, _, _ = await alpha_members(search_clients, make_user)
    assert (await root.get("admin/search")).json()["editable"] is False
    body = {"method": "ai", "compared_files": 30}
    for response in (await root.put("admin/search", json=body), await root.delete("admin/search")):
        assert (response.status_code, response.json()["code"]) == (409, "ai_settings_locked")


async def test_members_cannot_see_or_change_the_search_settings(
    search_app: FastAPI, search_clients: ClientFactory, make_user: MakeUser
) -> None:
    """Only instance admins use the routes, and only they get the size of a library."""
    root, viewer, alpha = await alpha_members(search_clients, make_user)
    await add_library(search_app, root, alpha)
    body = {"method": "ai", "compared_files": 30}
    for response in (
        await viewer.get("admin/search"),
        await viewer.put("admin/search", json=body),
        await viewer.delete("admin/search"),
    ):
        assert response.status_code == 403
    services = cast("Services", search_app.state.services)
    async with services.session_factory() as db:
        assert await db.scalar(text("SELECT largest_library()")) == 0
