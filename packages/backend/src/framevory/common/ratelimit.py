import hashlib

from redis.asyncio import Redis

from framevory.common.errors import RateLimitedError

KEY_PREFIX = "fv:ratelimit:"


def limiter_key(scope: str, value: str) -> str:
    """Build a Redis key that never contains the raw value, such as an email address."""
    digest = hashlib.sha256(value.encode("utf-8")).hexdigest()
    return f"{KEY_PREFIX}{scope}:{digest}"


class FailureLimiter:
    """Fixed-window counter of failed attempts per key."""

    def __init__(self, redis: Redis, window_seconds: int) -> None:
        self._redis = redis
        self._window = window_seconds

    async def ensure_allowed(self, limits: dict[str, int]) -> None:
        """Raise RateLimitedError when any key has reached its limit."""
        for key, limit in limits.items():
            count = await self._redis.get(key)
            if count is not None and int(count) >= limit:
                ttl = await self._redis.ttl(key)
                raise RateLimitedError(max(int(ttl), 1))

    async def register_failure(self, keys: list[str]) -> None:
        """Count one failure for each key and start its window if new."""
        async with self._redis.pipeline(transaction=True) as pipe:
            for key in keys:
                pipe.incr(key)
                pipe.expire(key, self._window, nx=True)
            await pipe.execute()

    async def reset(self, key: str) -> None:
        """Forget the failures recorded for a key."""
        await self._redis.delete(key)
