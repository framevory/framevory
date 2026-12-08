from dataclasses import dataclass

from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from framevory.audit.service import AuditLog
from framevory.auth.passwords import Passwords
from framevory.auth.service import AuthService
from framevory.auth.sessions import SessionService
from framevory.common.ratelimit import FailureLimiter
from framevory.config.schema import FramevoryConfig
from framevory.config.secrets import SecretResolver
from framevory.config.urls import redis_url
from framevory.db.engine import create_engine, database_url, session_factory


@dataclass(frozen=True)
class Services:
    """Process-wide resources shared by all requests."""

    config: FramevoryConfig
    engine: AsyncEngine
    session_factory: async_sessionmaker[AsyncSession]
    redis: Redis
    sessions: SessionService
    passwords: Passwords
    audit: AuditLog
    auth: AuthService

    @property
    def secure_cookies(self) -> bool:
        """Mark cookies Secure when the instance is served over HTTPS."""
        return self.config.instance.public_url.scheme == "https"

    async def close(self) -> None:
        """Release database and Redis connections."""
        await self.redis.aclose()
        await self.engine.dispose()


def build_services(config: FramevoryConfig, secrets: SecretResolver) -> Services:
    """Create the shared resources from configuration."""
    engine = create_engine(database_url(config.database, secrets))
    factory = session_factory(engine)
    redis = Redis.from_url(redis_url(config.redis, secrets))
    security = config.security
    sessions = SessionService(security)
    passwords = Passwords(security.min_password_length)
    audit = AuditLog(factory)
    limiter = FailureLimiter(redis, security.login_window_minutes * 60)
    auth = AuthService(security, sessions, passwords, limiter, audit)
    return Services(config, engine, factory, redis, sessions, passwords, audit, auth)
