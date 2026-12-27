import json
from collections.abc import AsyncIterator
from dataclasses import replace
from typing import Any, cast
from uuid import UUID, uuid4

import pytest
import pytest_asyncio
import respx
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from framevory.ai.adapters.catalog import ModelCatalog
from framevory.ai.errors import AiUnavailableError, ProviderNotAllowedError
from framevory.ai.http import ProviderClient
from framevory.ai.instance import InstanceAiLoader
from framevory.ai.limits import RedisRateLimiter
from framevory.ai.models import AiOverride, ConfiguredBy, UsageEvent, UsageStatus
from framevory.ai.ports import Usage
from framevory.ai.registry import AiTask, ProviderName
from framevory.ai.settings import AiSettingsService
from framevory.ai.usage import UsageLog, UsageRecord
from framevory.audit.service import AuditLog
from framevory.common.crypto import SecretBox
from framevory.config.schema import AiConfig, FramevoryConfig
from framevory.config.secrets import SecretResolver
from framevory.db.context import set_request_context
from framevory_api.app import create_app
from framevory_api.services import Services
from integration.support import MakeUser, create_org, invite_and_join, sign_in

OPENAI = "https://api.openai.com/v1"
LOCAL_ENDPOINT = "http://127.0.0.1:11434"
DESCRIPTION = {"choices": [{"message": {"content": '{"ok": true}'}}], "usage": {}}
AI_SETTINGS: dict[str, Any] = {
    "mode": "hybrid",
    "tasks": {
        "vision": {
            "provider": "openai",
            "model": "vision-model",
            "secret_ref": "ai_test",
            "requests_per_minute": 100,
            "pricing": {"input_per_million_tokens": "2.5", "output_per_million_tokens": "10"},
            "fallback": {"provider": "gemini", "model": "fallback-model", "secret_ref": "ai_test"},
        },
        "embedding": {
            "provider": "openai",
            "model": "embed-model",
            "secret_ref": "ai_test",
            "profile": "text-v1",
            "dimensions": 8,
        },
    },
    "allow_org_overrides": True,
    "org_providers": ["openai", "ollama"],
    "org_endpoints": [LOCAL_ENDPOINT],
}


@pytest_asyncio.fixture
async def ai_app(
    config: FramevoryConfig,
    secrets: SecretResolver,
    migrated: None,
    redis: Redis,
    monkeypatch: pytest.MonkeyPatch,
) -> AsyncIterator[FastAPI]:
    """Run the API with hosted AI defaults and organization overrides allowed."""
    monkeypatch.setenv("FRAMEVORY_SECRET_AI_TEST", "instance-key")
    ai = AiConfig.model_validate(AI_SETTINGS)
    app = create_app(config.model_copy(update={"ai": ai}), secrets)
    async with app.router.lifespan_context(app):
        yield app


async def _client(app: FastAPI, email: str) -> AsyncClient:
    """Return a signed-in client of the application."""
    client = AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver/api/v1/")
    await sign_in(client, email)
    return client


async def _alpha(app: FastAPI, make_user: MakeUser) -> tuple[AsyncClient, AsyncClient, str]:
    """Return an instance admin who also administers alpha, an alpha editor and alpha's id."""
    await make_user("root@example.com", admin=True)
    await make_user("editor@example.com")
    root = await _client(app, "root@example.com")
    editor = await _client(app, "editor@example.com")
    alpha = await create_org(root, "alpha")
    await invite_and_join(root, editor, alpha, "editor@example.com", "editor")
    return root, editor, alpha


def _services(app: FastAPI) -> Services:
    """Return the application's shared services."""
    return cast("Services", app.state.services)


async def test_instance_admin_sees_defaults_without_keys(
    ai_app: FastAPI, make_user: MakeUser
) -> None:
    """The provider page shows models, limits and policy, never secrets."""
    root, editor, _ = await _alpha(ai_app, make_user)
    response = await root.get("admin/providers")
    assert response.status_code == 200
    body = response.json()
    assert body["mode"] == "hybrid"
    vision = next(task for task in body["tasks"] if task["task"] == "vision")
    assert vision["endpoint"] == {
        "provider": "openai",
        "model": "vision-model",
        "base_url": None,
        "has_key": True,
        "connection_id": "openai",
    }
    assert vision["fallback"]["provider"] == "gemini"
    assert vision["pricing"]["input_per_million_tokens"] == "2.5"
    assert "instance-key" not in response.text
    assert (await editor.get("admin/providers")).status_code == 403
    assert (await editor.post("admin/providers/vision/test")).status_code == 403


@pytest.mark.respx(assert_all_called=False)
async def test_external_mode_smoke_test_without_gpu(
    ai_app: FastAPI, make_user: MakeUser, respx_mock: respx.MockRouter
) -> None:
    """Hosted endpoints answer the health checks; nothing needs a local GPU service."""
    root, _, _ = await _alpha(ai_app, make_user)
    chat = respx_mock.post(f"{OPENAI}/chat/completions").respond(json=DESCRIPTION)
    respx_mock.post(f"{OPENAI}/embeddings").respond(
        json={"data": [{"index": 0, "embedding": [0.125] * 8}]}
    )
    respx_mock.post(url__startswith="https://generativelanguage.googleapis.com/").respond(
        503, json={"error": {"message": "overloaded"}}
    )
    vision = (await root.post("admin/providers/vision/test")).json()
    embedding = (await root.post("admin/providers/embedding/test")).json()
    assert [(r["provider"], r["ok"], r["error_code"]) for r in vision] == [
        ("openai", True, None),
        ("gemini", False, "ai_unavailable"),
    ]
    assert embedding[0]["ok"]
    assert chat.calls.last.request.headers["authorization"] == "Bearer instance-key"
    audit = (await root.get("admin/audit")).json()["items"]
    assert sum(event["action"] == "ai.provider.test" for event in audit) == 3
    missing = await root.post("admin/providers/transcription/test")
    assert missing.status_code == 409
    assert missing.json()["code"] == "ai_not_configured"


async def test_org_admin_override_stays_inside_policy(ai_app: FastAPI, make_user: MakeUser) -> None:
    """Only allowed providers and approved endpoints are accepted, and only from admins."""
    root, editor, alpha = await _alpha(ai_app, make_user)
    settings = (await root.get(f"orgs/{alpha}/ai")).json()
    vision = next(task for task in settings["tasks"] if task["task"] == "vision")
    embedding = next(task for task in settings["tasks"] if task["task"] == "embedding")
    assert vision["providers"] == ["openai", "ollama"]
    assert vision["instance"]["base_url"] is None
    assert embedding["override_allowed"] is False
    assert settings["endpoints"] == [LOCAL_ENDPOINT]

    def put(client: AsyncClient, task: str, body: dict[str, Any]) -> Any:
        return client.put(f"orgs/{alpha}/ai/{task}", json=body)

    local = {"provider": "ollama", "model": "qwen3-vl", "base_url": LOCAL_ENDPOINT}
    assert (await put(editor, "vision", local)).status_code == 403
    denied = await put(root, "vision", {"provider": "gemini", "model": "m", "api_key": "k"})
    assert denied.json()["code"] == "provider_not_allowed"
    elsewhere = await put(root, "vision", {**local, "base_url": "http://127.0.0.2:11434"})
    assert elsewhere.json()["code"] == "endpoint_not_approved"
    assert (await put(root, "embedding", local)).json()["code"] == "provider_not_allowed"
    missing_key = await put(root, "assistant", {"provider": "openai", "model": "m"})
    assert missing_key.json()["code"] == "api_key_required"
    no_address = await put(root, "vision", {"provider": "ollama", "model": "m"})
    assert no_address.json()["code"] == "endpoint_required"

    saved = await put(root, "vision", local)
    assert saved.status_code == 200, saved.text
    vision = next(task for task in saved.json()["tasks"] if task["task"] == "vision")
    assert vision["override"] == {
        "provider": "ollama",
        "model": "qwen3-vl",
        "base_url": LOCAL_ENDPOINT,
        "has_key": False,
    }
    assert (await editor.delete(f"orgs/{alpha}/ai/vision")).status_code == 403
    assert (await root.delete(f"orgs/{alpha}/ai/vision")).status_code == 204
    assert (await root.delete(f"orgs/{alpha}/ai/vision")).status_code == 404
    events = (await root.get(f"orgs/{alpha}/audit")).json()["items"]
    outcomes = [(e["action"], e["result"]) for e in events if e["action"].startswith("ai.")]
    assert sorted(outcomes) == [
        ("ai.override.delete", "success"),
        ("ai.override.set", "denied"),
        ("ai.override.set", "denied"),
        ("ai.override.set", "success"),
    ]


@pytest.mark.respx(assert_all_called=False)
async def test_org_key_is_sealed_kept_and_accounted(
    ai_app: FastAPI,
    make_user: MakeUser,
    respx_mock: respx.MockRouter,
    app_sessions: async_sessionmaker[AsyncSession],
) -> None:
    """A BYOK key is stored encrypted, reused on later edits and its usage is reported."""
    root, editor, alpha = await _alpha(ai_app, make_user)
    body = {"provider": "openai", "model": "org-model", "api_key": "org-secret-key"}
    response = await root.put(f"orgs/{alpha}/ai/vision", json=body)
    assert response.status_code == 200
    assert "org-secret-key" not in response.text
    kept = await root.put(f"orgs/{alpha}/ai/vision", json={"provider": "openai", "model": "m2"})
    assert kept.status_code == 200, kept.text
    async with app_sessions() as db, db.begin():
        await set_request_context(db, tenant_id=UUID(alpha))
        stored = await db.scalar(select(AiOverride))
    assert stored is not None
    assert stored.credentials is not None
    assert b"org-secret-key" not in stored.credentials

    chat = respx_mock.post(f"{OPENAI}/chat/completions").respond(
        json={**DESCRIPTION, "usage": {"prompt_tokens": 40, "completion_tokens": 2}}
    )
    [result] = (await root.post(f"orgs/{alpha}/ai/vision/test")).json()
    assert result["ok"]
    assert result["configured_by"] == "organization"
    assert chat.calls.last.request.headers["authorization"] == "Bearer org-secret-key"
    assert json.loads(chat.calls.last.request.content)["model"] == "m2"
    assert (await editor.post(f"orgs/{alpha}/ai/vision/test")).status_code == 403

    usage = await root.get(f"orgs/{alpha}/ai-usage", params={"days": 7})
    assert usage.status_code == 200
    [total] = usage.json()["totals"]
    assert total["configured_by"] == "organization"
    assert (total["requests"], total["input_tokens"], total["output_tokens"]) == (1, 40, 2)
    assert total["estimated_cost"] is None
    assert usage.json()["daily"][0]["requests"] == 1
    assert (await editor.get(f"orgs/{alpha}/ai-usage")).status_code == 403


async def test_org_admin_lists_the_models_of_an_account(
    ai_app: FastAPI, make_user: MakeUser, respx_mock: respx.MockRouter
) -> None:
    """The list comes from the provider with the entered key, later with the stored one."""
    root, editor, alpha = await _alpha(ai_app, make_user)
    listed = respx_mock.get(f"{OPENAI}/models").respond(
        json={"data": [{"id": "gpt-new", "created": 9}, {"id": "text-embedding-new"}]}
    )
    path = f"orgs/{alpha}/ai/vision/models"
    account = {"provider": "openai", "api_key": "org-secret-key"}
    assert (await editor.post(path, json=account)).status_code == 403
    without_key = await root.post(path, json={"provider": "openai"})
    assert without_key.json()["code"] == "api_key_required"
    refused = await root.post(path, json={**account, "provider": "anthropic"})
    assert refused.json()["code"] == "provider_not_allowed"
    models = await root.post(path, json=account)
    assert models.json() == {"models": [{"id": "gpt-new", "name": None}]}
    saved = await root.put(f"orgs/{alpha}/ai/vision", json={**account, "model": "gpt-new"})
    assert saved.status_code == 200, saved.text
    assert (await root.post(path, json={"provider": "openai"})).status_code == 200
    assert listed.calls.last.request.headers["authorization"] == "Bearer org-secret-key"
    assert listed.call_count == 2


async def test_blocked_override_fails_closed(
    ai_app: FastAPI,
    make_user: MakeUser,
    secrets: SecretResolver,
    app_sessions: async_sessionmaker[AsyncSession],
) -> None:
    """When the policy no longer allows an override, requests fail instead of moving data."""
    root, _, alpha = await _alpha(ai_app, make_user)
    local = {"provider": "ollama", "model": "qwen3-vl", "base_url": LOCAL_ENDPOINT}
    assert (await root.put(f"orgs/{alpha}/ai/vision", json=local)).status_code == 200
    stricter = AiConfig.model_validate({**AI_SETTINGS, "allow_org_overrides": False})
    services = _services(ai_app)
    box = SecretBox(b"unused")
    async with AsyncClient() as http:
        settings = AiSettingsService(
            InstanceAiLoader(stricter, secrets, box, app_sessions),
            ModelCatalog(ProviderClient(http)),
            box,
            app_sessions,
            AuditLog(app_sessions),
        )
        with pytest.raises(ProviderNotAllowedError):
            await settings.plan(UUID(alpha), AiTask.VISION)
    plan = await services.ai.settings.plan(UUID(alpha), AiTask.VISION)
    assert plan.routes[0].endpoint.base_url == LOCAL_ENDPOINT
    assert plan.routes[0].configured_by is ConfiguredBy.ORGANIZATION


async def test_usage_is_idempotent_and_tenant_scoped(
    ai_app: FastAPI, make_user: MakeUser, app_sessions: async_sessionmaker[AsyncSession]
) -> None:
    """A repeated key is counted once and other organizations never see the rows."""
    root, _, alpha = await _alpha(ai_app, make_user)
    beta = await create_org(root, "beta")
    log = UsageLog(app_sessions)
    record = UsageRecord(
        tenant_id=UUID(alpha),
        task=AiTask.EMBEDDING,
        purpose="indexing",
        provider=ProviderName.OPENAI,
        model="embed-model",
        configured_by=ConfiguredBy.INSTANCE,
        status=UsageStatus.SUCCEEDED,
        usage=Usage(input_tokens=5),
        latency_ms=12,
        idempotency_key="asset-1:embedding",
    )
    await log.record(record)
    await log.record(record)
    await log.record(
        replace(record, status=UsageStatus.FAILED, usage=Usage(), idempotency_key=None)
    )
    alpha_usage = (await root.get(f"orgs/{alpha}/ai-usage")).json()["totals"]
    assert [(t["requests"], t["failures"], t["input_tokens"]) for t in alpha_usage] == [(2, 1, 5)]
    assert (await root.get(f"orgs/{beta}/ai-usage")).json()["totals"] == []
    async with app_sessions() as db, db.begin():
        await set_request_context(db, tenant_id=UUID(beta))
        assert (await db.scalars(select(UsageEvent))).all() == []


async def test_redis_rate_limit_is_shared(redis: Redis) -> None:
    """Every process counts against the same window."""
    scope = f"test:{uuid4()}"
    first, second = RedisRateLimiter(redis), RedisRateLimiter(redis)
    await first.acquire(scope, 2)
    await second.acquire(scope, 2)
    with pytest.raises(AiUnavailableError) as caught:
        await first.acquire(scope, 2)
    assert caught.value.code == "ai_rate_limited"
    assert caught.value.retry_after is not None
    assert 0 < caught.value.retry_after <= 60
    await redis.delete(*[key async for key in redis.scan_iter(f"fv:ai:rpm:{scope}:*")])
