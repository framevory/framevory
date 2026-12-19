import asyncio
from dataclasses import dataclass
from typing import Any, cast
from uuid import uuid4

import pytest
from redis.asyncio import Redis

from framevory.ai.gateway import AiGateway
from framevory.config.schema import SearchConfig
from framevory.media.models import EmbeddingProfile
from framevory.search import service
from framevory.search.service import QueryEmbedder

TIMEOUT_SECONDS = 0.05


@dataclass
class Reply:
    """The part of an embedding reply that the query embedder reads."""

    vectors: list[list[float]]


class SlowGateway:
    """A provider that answers only after release, like a model that is still loading."""

    def __init__(self) -> None:
        self.calls = 0
        self.release = asyncio.Event()

    async def embed(self, tenant_id: Any, texts: list[str], **_: Any) -> Reply:
        """Count the call and wait for release."""
        self.calls += 1
        await self.release.wait()
        return Reply([[3.0, 4.0]])


class MemoryRedis:
    """The two cache calls of the query embedder, in memory."""

    def __init__(self) -> None:
        self.values: dict[str, bytes] = {}

    async def get(self, key: str) -> bytes | None:
        """Return a stored value."""
        return self.values.get(key)

    async def set(self, key: str, value: bytes, ex: int | None = None) -> None:
        """Store a value."""
        self.values[key] = value


def _embedder() -> tuple[QueryEmbedder, SlowGateway, MemoryRedis, EmbeddingProfile]:
    """Return a query embedder with a slow provider and an in-memory cache."""
    gateway, redis = SlowGateway(), MemoryRedis()
    config = SearchConfig(query_timeout_seconds=TIMEOUT_SECONDS)
    embedder = QueryEmbedder(cast(AiGateway, gateway), cast(Redis, redis), config, ["p"])
    profile = EmbeddingProfile(id=uuid4(), name="p", model="m", dimensions=2, active=True)
    return embedder, gateway, redis, profile


async def _cached(redis: MemoryRedis, count: int) -> None:
    """Wait until the background calls have stored their vectors."""
    for _ in range(200):
        if len(redis.values) >= count:
            return
        await asyncio.sleep(0.01)
    raise AssertionError("the query vector did not reach the cache")


async def test_a_slow_query_vector_finishes_and_reaches_the_cache() -> None:
    """Search stops waiting at the limit, but the call continues once and fills the cache."""
    embedder, gateway, redis, profile = _embedder()
    tenant = uuid4()
    assert await embedder.vector(tenant, profile, "red car") is None
    assert await embedder.vector(tenant, profile, "red car") is None
    assert gateway.calls == 1
    gateway.release.set()
    await _cached(redis, 1)
    assert await embedder.vector(tenant, profile, "red car") == pytest.approx([0.6, 0.8])
    assert gateway.calls == 1


async def test_too_many_slow_queries_start_no_more_calls(monkeypatch: pytest.MonkeyPatch) -> None:
    """When the limit of running calls is reached, a new query does not call the provider."""
    monkeypatch.setattr(service, "MAX_PENDING_QUERIES", 1)
    embedder, gateway, redis, profile = _embedder()
    tenant = uuid4()
    assert await embedder.vector(tenant, profile, "red car") is None
    assert await embedder.vector(tenant, profile, "blue boat") is None
    assert gateway.calls == 1
    gateway.release.set()
    await _cached(redis, 1)
