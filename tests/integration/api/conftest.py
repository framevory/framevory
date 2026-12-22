from collections.abc import AsyncIterator
from contextlib import AsyncExitStack
from pathlib import Path
from typing import Any

import pytest
import pytest_asyncio
import respx
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from redis.asyncio import Redis

from fake_ai import FakeProvider
from framevory.config.schema import AiConfig, FramevoryConfig, LocalRootConfig
from framevory.config.secrets import SecretResolver
from framevory_api.app import create_app
from integration.search_support import OPENAI, SEARCH_AI_SETTINGS
from integration.support import ClientFactory


@pytest_asyncio.fixture
async def api_app(
    config: FramevoryConfig, secrets: SecretResolver, migrated: None, redis: Redis
) -> AsyncIterator[FastAPI]:
    """Run the API application with its lifespan against the test services."""
    app = create_app(config, secrets)
    async with app.router.lifespan_context(app):
        yield app


@pytest.fixture
def media_root(tmp_path: Path) -> Path:
    """Return an empty folder that the storage test application exposes as a local root."""
    root = tmp_path / "media"
    root.mkdir()
    return root


@pytest_asyncio.fixture
async def storage_app(
    config: FramevoryConfig,
    secrets: SecretResolver,
    migrated: None,
    redis: Redis,
    media_root: Path,
) -> AsyncIterator[FastAPI]:
    """Run the API with a local root for the alpha organization and private endpoints allowed."""
    storage = config.storage.model_copy(
        update={
            "local_roots": (
                LocalRootConfig(
                    id="media", display_name="Media", path=str(media_root), organizations=("alpha",)
                ),
            ),
            "allow_private_endpoints": True,
            "deleted_retention_days": 0,
        }
    )
    app = create_app(config.model_copy(update={"storage": storage}), secrets)
    async with app.router.lifespan_context(app):
        yield app


async def _client_factory(app: FastAPI) -> AsyncIterator[ClientFactory]:
    """Yield a factory of browser-like clients for one application."""
    async with AsyncExitStack() as stack:

        def factory() -> AsyncClient:
            client = AsyncClient(
                transport=ASGITransport(app=app), base_url="http://testserver/api/v1/"
            )
            stack.push_async_callback(client.aclose)
            return client

        yield factory


@pytest_asyncio.fixture
async def new_client(api_app: FastAPI) -> AsyncIterator[ClientFactory]:
    """Create independent browser-like clients that each keep their own cookies."""
    async for factory in _client_factory(api_app):
        yield factory


@pytest_asyncio.fixture
async def storage_client(storage_app: FastAPI) -> AsyncIterator[ClientFactory]:
    """Create clients of the storage test application."""
    async for factory in _client_factory(storage_app):
        yield factory


@pytest_asyncio.fixture
async def client(new_client: ClientFactory) -> AsyncClient:
    """Return a single anonymous client."""
    return new_client()


@pytest.fixture
def ai_settings() -> dict[str, Any]:
    """Return the AI settings of the search test application; a test can replace them."""
    return SEARCH_AI_SETTINGS


@pytest_asyncio.fixture
async def search_app(
    config: FramevoryConfig,
    secrets: SecretResolver,
    migrated: None,
    redis: Redis,
    media_root: Path,
    ai_settings: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
) -> AsyncIterator[FastAPI]:
    """Run the API with hosted AI, a low similarity floor and a local root for alpha."""
    monkeypatch.setenv("FRAMEVORY_SECRET_AI_TEST", "instance-key")
    root = LocalRootConfig(
        id="media", display_name="Media", path=str(media_root), organizations=("alpha",)
    )
    storage = config.storage.model_copy(update={"local_roots": (root,)})
    search = config.search.model_copy(update={"min_similarity": 0.2})
    ai = AiConfig.model_validate(ai_settings)
    app = create_app(
        config.model_copy(update={"storage": storage, "ai": ai, "search": search}), secrets
    )
    async with app.router.lifespan_context(app):
        yield app


@pytest_asyncio.fixture
async def search_clients(search_app: FastAPI) -> AsyncIterator[ClientFactory]:
    """Create clients of the search test application."""
    async for factory in _client_factory(search_app):
        yield factory


@pytest.fixture
def fake_provider(respx_mock: respx.MockRouter) -> FakeProvider:
    """Mock the hosted provider with deterministic answers; other requests fail the test."""
    return FakeProvider(respx_mock, OPENAI)
