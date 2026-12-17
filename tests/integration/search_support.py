from typing import Any

from fastapi import FastAPI
from httpx import AsyncClient

from fake_ai import scene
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

OPENAI = "https://api.openai.com/v1"
SEARCH_AI_SETTINGS: dict[str, Any] = {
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
        "assistant": {"provider": "openai", "model": "chat-model", "secret_ref": "ai_test"},
    },
}
LIBRARY = (
    ("IMG_0001.jpg", "red", (320, 240), "2023:05:10 09:00:00"),
    ("beach-holiday.jpg", "blue", (320, 240), "2024:07:15 12:00:00"),
    ("morning-walk.jpg", "green", (240, 320), "2024:10:01 08:00:00"),
)


async def alpha_members(
    clients: ClientFactory, make_user: MakeUser
) -> tuple[AsyncClient, AsyncClient, str]:
    """Return alpha's admin, a viewer and alpha's id."""
    await make_user("root@example.com", admin=True)
    root = clients()
    await sign_in(root, "root@example.com")
    alpha = await create_org(root, "alpha")
    await make_user("viewer@example.com")
    viewer = clients()
    await sign_in(viewer, "viewer@example.com")
    await invite_and_join(root, viewer, alpha, "viewer@example.com", "viewer")
    return root, viewer, alpha


async def alpha_team(
    clients: ClientFactory, make_user: MakeUser
) -> tuple[AsyncClient, AsyncClient, AsyncClient, str]:
    """Return alpha's admin, an editor, a viewer and alpha's id."""
    root, viewer, alpha = await alpha_members(clients, make_user)
    await make_user("editor@example.com")
    editor = clients()
    await sign_in(editor, "editor@example.com")
    await invite_and_join(root, editor, alpha, "editor@example.com", "editor")
    return root, editor, viewer, alpha


async def asset_ids(client: AsyncClient, org_id: str) -> dict[str, str]:
    """Return the id of each visible asset by name."""
    response = await client.get(f"orgs/{org_id}/assets")
    assert response.status_code == 200, response.text
    return {item["name"]: item["id"] for item in response.json()["items"]}


async def add_library(app: FastAPI, client: AsyncClient, org_id: str) -> None:
    """Upload the three scene pictures and index them."""
    for index, (name, color, size, taken) in enumerate(LIBRARY):
        data = jpeg(scene(color, *size), taken=taken)
        await upload_file(client, org_id, name, data, key=f"library-{index:04d}")
    await run_jobs(app)


async def search(client: AsyncClient, org_id: str, query: str, **body: Any) -> dict[str, Any]:
    """Search and return the decoded response."""
    response = await client.post(f"orgs/{org_id}/search", json={"query": query, **body})
    assert response.status_code == 200, response.text
    result: dict[str, Any] = response.json()
    return result


def names(result: dict[str, Any]) -> list[str]:
    """Return the asset names of search hits in rank order."""
    return [hit["asset"]["name"] for hit in result["hits"]]
