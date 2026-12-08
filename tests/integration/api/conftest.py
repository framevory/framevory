from collections.abc import AsyncIterator
from contextlib import AsyncExitStack

import pytest_asyncio
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from redis.asyncio import Redis

from framevory.config.schema import FramevoryConfig
from framevory.config.secrets import SecretResolver
from framevory_api.app import create_app
from integration.support import ClientFactory


@pytest_asyncio.fixture
async def api_app(
    config: FramevoryConfig, secrets: SecretResolver, migrated: None, redis: Redis
) -> AsyncIterator[FastAPI]:
    """Run the API application with its lifespan against the test services."""
    app = create_app(config, secrets)
    async with app.router.lifespan_context(app):
        yield app


@pytest_asyncio.fixture
async def new_client(api_app: FastAPI) -> AsyncIterator[ClientFactory]:
    """Create independent browser-like clients that each keep their own cookies."""
    async with AsyncExitStack() as stack:

        def factory() -> AsyncClient:
            client = AsyncClient(
                transport=ASGITransport(app=api_app), base_url="http://testserver/api/v1/"
            )
            stack.push_async_callback(client.aclose)
            return client

        yield factory


@pytest_asyncio.fixture
async def client(new_client: ClientFactory) -> AsyncClient:
    """Return a single anonymous client."""
    return new_client()
