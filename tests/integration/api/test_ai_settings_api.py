import json
from collections.abc import AsyncIterator
from typing import Any, cast
from uuid import uuid4

import pytest
import pytest_asyncio
import respx
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient, Response
from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from framevory.ai.errors import AiNotConfiguredError
from framevory.ai.models import AiConnection
from framevory.ai.registry import AiTask
from framevory.config.schema import AiConfig, FramevoryConfig
from framevory.config.secrets import SecretResolver
from framevory_api.app import create_app
from framevory_api.services import Services
from integration.support import MakeUser, sign_in

OPENAI = "https://api.openai.com/v1"
ANTHROPIC = "https://api.anthropic.com/v1"
SERVER = "http://127.0.0.1:9000/v1"
CHAT_REPLY = {"choices": [{"message": {"content": '{"ok": true}'}}]}
CLAUDE_REPLY = {"content": [{"type": "text", "text": '{"ok": true}'}], "usage": {}}
AI_SETTINGS: dict[str, Any] = {
    "mode": "external",
    "tasks": {
        "vision": {"provider": "openai", "model": "file-model", "secret_ref": "ai_test"},
        "embedding": {
            "provider": "openai",
            "model": "embed-model",
            "secret_ref": "ai_test",
            "profile": "text-v1",
            "dimensions": 8,
        },
    },
}


@pytest_asyncio.fixture
async def ai_app(
    config: FramevoryConfig,
    secrets: SecretResolver,
    migrated: None,
    redis: Redis,
    monkeypatch: pytest.MonkeyPatch,
    request: pytest.FixtureRequest,
) -> AsyncIterator[FastAPI]:
    """Run the API with one provider in the configuration file."""
    monkeypatch.setenv("FRAMEVORY_SECRET_AI_TEST", "file-key")
    changes: dict[str, Any] = getattr(request, "param", {})
    ai = AiConfig.model_validate({**AI_SETTINGS, **changes})
    app = create_app(config.model_copy(update={"ai": ai}), secrets)
    async with app.router.lifespan_context(app):
        yield app


async def _admin(app: FastAPI, make_user: MakeUser) -> AsyncClient:
    """Return a signed-in instance admin."""
    await make_user("root@example.com", admin=True)
    client = AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver/api/v1/")
    await sign_in(client, "root@example.com")
    return client


def _task(body: dict[str, Any], name: str) -> dict[str, Any]:
    """Return one task of the settings."""
    return next(task for task in body["tasks"] if task["task"] == name)


def _connection(body: dict[str, Any], provider: str) -> dict[str, Any]:
    """Return the connection of a provider."""
    return next(item for item in body["connections"] if item["provider"] == provider)


def _models(mock: respx.MockRouter, base: str, *names: str) -> respx.Route:
    """Let a provider offer some models."""
    return mock.get(f"{base}/models").respond(json={"data": [{"id": name} for name in names]})


async def test_the_file_settings_show_as_connections(ai_app: FastAPI, make_user: MakeUser) -> None:
    """The page starts from the configuration file and offers every provider."""
    root = await _admin(ai_app, make_user)
    response = await root.get("admin/providers")
    body = response.json()
    assert body["editable"] is True
    assert body["connections"] == [
        {
            "id": "openai",
            "provider": "openai",
            "name": None,
            "base_url": OPENAI,
            "has_key": True,
            "origin": "config",
            "in_config": True,
            "tasks": ["vision", "embedding"],
        }
    ]
    offered = {item["provider"]: item for item in body["providers"]}
    assert offered["xai"]["default_base_url"] == "https://api.grok.com/v1"
    assert offered["other"]["default_base_url"] is None
    assert "file-key" not in response.text


async def test_a_new_provider_serves_a_task_without_a_restart(
    ai_app: FastAPI,
    make_user: MakeUser,
    respx_mock: respx.MockRouter,
    app_sessions: async_sessionmaker[AsyncSession],
) -> None:
    """Connect, choose a live model, use it, then return to the configuration file."""
    root = await _admin(ai_app, make_user)
    services = cast("Services", ai_app.state.services)
    _models(respx_mock, ANTHROPIC, "claude-new")
    messages = respx_mock.post(f"{ANTHROPIC}/messages").respond(json=CLAUDE_REPLY)
    account = {"provider": "anthropic", "api_key": " entered-key "}
    connected = await root.post("admin/providers/connections", json=account)
    assert connected.status_code == 201, connected.text
    assert "entered-key" not in connected.text
    assert _connection(connected.json(), "anthropic")["origin"] == "database"
    again = await root.post("admin/providers/connections", json=account)
    assert again.json()["code"] == "ai_connection_exists"
    async with app_sessions() as db:
        stored = (await db.scalars(select(AiConnection))).one()
    assert stored.credentials is not None
    assert b"entered-key" not in stored.credentials

    listed = await root.get(
        "admin/providers/connections/anthropic/models", params={"task": "vision"}
    )
    assert listed.json() == {"models": [{"id": "claude-new", "name": None}]}
    choice = {
        "connection_id": "anthropic",
        "model": "claude-new",
        "pricing": {
            "currency": "USD",
            "input_per_million_tokens": "2",
            "output_per_million_tokens": "10",
        },
    }
    changed = await root.put("admin/providers/tasks/vision", json=choice)
    assert changed.status_code == 200, changed.text
    assert json.loads(messages.calls.last.request.content)["model"] == "claude-new"
    assert messages.calls.last.request.headers["x-api-key"] == "entered-key"
    vision = _task(changed.json(), "vision")
    assert (vision["origin"], vision["endpoint"]["model"]) == ("database", "claude-new")
    assert vision["pricing"]["currency"] == "USD"
    plan = await services.ai.settings.plan(None, AiTask.VISION)
    assert plan.routes[0].endpoint.api_key == "entered-key"

    used = await root.delete("admin/providers/connections/anthropic")
    assert used.json()["code"] == "ai_connection_in_use"
    assert (await root.delete("admin/providers/tasks/vision")).status_code == 204
    assert (await root.delete("admin/providers/tasks/vision")).status_code == 404
    assert (await root.delete("admin/providers/connections/anthropic")).status_code == 204
    plan = await services.ai.settings.plan(None, AiTask.VISION)
    assert plan.routes[0].endpoint.model == "file-model"
    events = (await root.get("admin/audit")).json()["items"]
    assert [event["action"] for event in events if event["action"].startswith("ai.")] == [
        "ai.connection.delete",
        "ai.task.delete",
        "ai.task.set",
        "ai.connection.set",
    ]


async def test_a_new_key_replaces_the_file_for_every_task(
    ai_app: FastAPI, make_user: MakeUser, respx_mock: respx.MockRouter
) -> None:
    """Search uses the entered key too; removal brings the key of the file back."""
    root = await _admin(ai_app, make_user)
    services = cast("Services", ai_app.state.services)
    route = _models(respx_mock, OPENAI, "gpt-new")
    path = "admin/providers/connections/openai"
    assert (await root.put(path, json={})).json()["code"] == "api_key_required"
    fixed = await root.put(path, json={"api_key": "k", "base_url": "https://elsewhere.test/v1"})
    assert fixed.json()["code"] == "endpoint_fixed"
    odd = await root.put(path, json={"api_key": "two words"})
    assert odd.json()["code"] == "api_key_invalid"
    in_file = await root.delete(path)
    assert in_file.json()["code"] == "ai_connection_in_file"
    assert not route.called

    changed = await root.put(path, json={"api_key": "entered-key"})
    assert changed.status_code == 200, changed.text
    assert _connection(changed.json(), "openai")["origin"] == "database"
    assert (await root.put(path, json={})).status_code == 200
    for plan in (
        await services.ai.settings.plan(None, AiTask.VISION),
        await services.ai.settings.plan_profile("text-v1"),
    ):
        assert plan.routes[0].endpoint.api_key == "entered-key"
    assert (await root.delete(path)).status_code == 204
    plan = await services.ai.settings.plan_profile("text-v1")
    assert plan.routes[0].endpoint.api_key == "file-key"


async def test_a_refused_key_or_model_is_not_stored(
    ai_app: FastAPI, make_user: MakeUser, respx_mock: respx.MockRouter
) -> None:
    """The settings stay as they are when a test fails."""
    root = await _admin(ai_app, make_user)
    refusal = Response(401, json={"error": {"message": "wrong key"}})
    respx_mock.get(f"{ANTHROPIC}/models").mock(return_value=refusal)
    account = {"provider": "anthropic", "api_key": "wrong"}
    failed = await root.post("admin/providers/connections", json=account)
    assert (failed.status_code, failed.json()["code"]) == (502, "ai_auth_failed")
    respx_mock.post(f"{OPENAI}/chat/completions").respond(
        404, json={"error": {"message": "no such model"}}
    )
    choice = {"connection_id": "openai", "model": "missing"}
    refused = await root.put("admin/providers/tasks/assistant", json=choice)
    assert refused.json()["code"] == "ai_model_refused"
    assert "no such model" in refused.json()["detail"]
    fixed = await root.put("admin/providers/tasks/embedding", json=choice)
    assert fixed.json()["code"] == "ai_task_fixed"
    unknown = await root.put(
        "admin/providers/tasks/assistant", json={**choice, "connection_id": str(uuid4())}
    )
    assert unknown.status_code == 404
    body = (await root.get("admin/providers")).json()
    assert [item["id"] for item in body["connections"]] == ["openai"]
    assert [task["task"] for task in body["tasks"]] == ["vision", "embedding"]


async def test_another_service_has_a_free_address_and_model(
    ai_app: FastAPI, make_user: MakeUser, respx_mock: respx.MockRouter
) -> None:
    """A service with the OpenAI API needs no model list and no key."""
    root = await _admin(ai_app, make_user)
    respx_mock.get(f"{SERVER}/models").respond(404)
    chat = respx_mock.post(f"{SERVER}/chat/completions").respond(json=CHAT_REPLY)
    respx_mock.post(f"{OPENAI}/chat/completions").respond(json=CHAT_REPLY)
    path = "admin/providers/connections"
    missing = await root.post(path, json={"provider": "other"})
    assert missing.json()["code"] == "endpoint_required"
    metadata = await root.post(
        path, json={"provider": "other", "base_url": "http://169.254.169.254/v1"}
    )
    assert metadata.json()["code"] == "endpoint_not_allowed"
    service = {"provider": "other", "name": "My service", "base_url": f"{SERVER}/"}
    added = await root.post(path, json=service)
    assert added.status_code == 201, added.text
    other = _connection(added.json(), "other")
    assert (other["name"], other["base_url"], other["has_key"]) == ("My service", SERVER, False)
    listed = await root.get(f"{path}/{other['id']}/models", params={"task": "assistant"})
    assert listed.json()["code"] == "ai_request_rejected"
    choice = {
        "connection_id": other["id"],
        "model": "my-model",
        "fallback": {"connection_id": "openai", "model": "gpt-new"},
    }
    saved = await root.put("admin/providers/tasks/assistant", json=choice)
    assert saved.status_code == 200, saved.text
    assert json.loads(chat.calls.last.request.content)["model"] == "my-model"
    assistant = _task(saved.json(), "assistant")
    assert assistant["endpoint"]["connection_id"] == other["id"]
    assert assistant["fallback"]["model"] == "gpt-new"


async def test_the_mode_must_fit_every_provider_in_use(
    ai_app: FastAPI, make_user: MakeUser
) -> None:
    """The policy permits organization providers and keeps the running tasks."""
    root = await _admin(ai_app, make_user)
    local = {"provider": "ollama", "base_url": "http://127.0.0.1:11434"}
    refused = await root.post("admin/providers/connections", json=local)
    assert refused.json()["code"] == "provider_not_allowed"
    policy: dict[str, Any] = {
        "mode": "local",
        "allow_org_overrides": True,
        "org_providers": ["ollama"],
        "org_endpoints": ["http://127.0.0.1:11434/"],
    }
    in_use = await root.put("admin/providers/policy", json=policy)
    assert in_use.json()["code"] == "ai_mode_in_use"
    outside = await root.put("admin/providers/policy", json={**policy, "mode": "external"})
    assert outside.json()["code"] == "provider_not_allowed"
    saved = await root.put("admin/providers/policy", json={**policy, "mode": "hybrid"})
    assert saved.status_code == 200, saved.text
    body = saved.json()
    assert (body["mode"], body["policy_origin"]) == ("hybrid", "database")
    assert body["org_providers"] == ["ollama"]
    assert body["org_endpoints"] == ["http://127.0.0.1:11434"]
    assert (await root.delete("admin/providers/policy")).status_code == 204
    assert (await root.delete("admin/providers/policy")).status_code == 404
    body = (await root.get("admin/providers")).json()
    assert (body["mode"], body["policy_origin"]) == ("external", "config")


@pytest.mark.parametrize("ai_app", [{"editable": False}], indirect=True)
async def test_the_file_can_lock_the_settings(ai_app: FastAPI, make_user: MakeUser) -> None:
    """With editable off the page only shows the configuration file."""
    root = await _admin(ai_app, make_user)
    assert (await root.get("admin/providers")).json()["editable"] is False
    account = {"provider": "anthropic", "api_key": "k"}
    policy = {"mode": "hybrid", "allow_org_overrides": False}
    choice = {"connection_id": "openai", "model": "m"}
    for response in (
        await root.post("admin/providers/connections", json=account),
        await root.put("admin/providers/tasks/vision", json=choice),
        await root.put("admin/providers/policy", json=policy),
    ):
        assert (response.status_code, response.json()["code"]) == (409, "ai_settings_locked")


async def test_a_choice_without_its_connection_serves_nothing(
    ai_app: FastAPI,
    make_user: MakeUser,
    respx_mock: respx.MockRouter,
    config: FramevoryConfig,
    secrets: SecretResolver,
) -> None:
    """When the file loses a provider, its task stops instead of moving to another one."""
    root = await _admin(ai_app, make_user)
    respx_mock.post(f"{OPENAI}/chat/completions").respond(json=CHAT_REPLY)
    choice = {"connection_id": "openai", "model": "gpt-new"}
    assert (await root.put("admin/providers/tasks/vision", json=choice)).status_code == 200
    gemini = {"provider": "gemini", "model": "file-model", "secret_ref": "ai_test"}
    moved = AiConfig.model_validate({"tasks": {"vision": gemini}})
    app = create_app(config.model_copy(update={"ai": moved}), secrets)
    async with app.router.lifespan_context(app):
        services = cast("Services", app.state.services)
        with pytest.raises(AiNotConfiguredError):
            await services.ai.settings.plan(None, AiTask.VISION)


async def test_only_instance_admins_change_ai_settings(
    ai_app: FastAPI, make_user: MakeUser
) -> None:
    """Every route refuses a normal user."""
    await make_user("user@example.com")
    client = AsyncClient(transport=ASGITransport(app=ai_app), base_url="http://testserver/api/v1/")
    await sign_in(client, "user@example.com")
    path = "admin/providers"
    choice = {"connection_id": "openai", "model": "m"}
    for response in (
        await client.post(f"{path}/connections", json={"provider": "anthropic", "api_key": "k"}),
        await client.put(f"{path}/connections/openai", json={"api_key": "k"}),
        await client.delete(f"{path}/connections/openai"),
        await client.get(f"{path}/connections/openai/models", params={"task": "vision"}),
        await client.put(f"{path}/tasks/vision", json=choice),
        await client.delete(f"{path}/tasks/vision"),
        await client.put(f"{path}/policy", json={"mode": "hybrid", "allow_org_overrides": True}),
        await client.delete(f"{path}/policy"),
    ):
        assert response.status_code == 403
