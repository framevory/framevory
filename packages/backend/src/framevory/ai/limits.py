import time
from collections.abc import Callable
from typing import Protocol

from redis.asyncio import Redis

from framevory.ai.errors import AiUnavailableError

KEY_PREFIX = "fv:ai:rpm:"
WINDOW_SECONDS = 60


class RateLimiter(Protocol):
    """Admits provider requests up to a rate per scope."""

    async def acquire(self, scope: str, per_minute: int) -> None:
        """Count one request or raise ai_rate_limited."""


class RedisRateLimiter:
    """Fixed one-minute windows shared by all API and worker processes."""

    def __init__(self, redis: Redis, clock: Callable[[], float] = time.time) -> None:
        self._redis = redis
        self._clock = clock

    async def acquire(self, scope: str, per_minute: int) -> None:
        """Count one request in the current window or refuse it."""
        now = self._clock()
        key = f"{KEY_PREFIX}{scope}:{int(now // WINDOW_SECONDS)}"
        async with self._redis.pipeline(transaction=True) as pipe:
            pipe.incr(key)
            pipe.expire(key, WINDOW_SECONDS * 2)
            count, _ = await pipe.execute()
        if int(count) > per_minute:
            raise AiUnavailableError(
                "The configured request rate for this AI task is reached",
                code="ai_rate_limited",
                retry_after=WINDOW_SECONDS - now % WINDOW_SECONDS,
            )
