from collections.abc import AsyncIterator
from pathlib import Path

import pytest
import pytest_asyncio
from redis.asyncio import Redis
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from framevory.auth.models import User
from framevory.auth.passwords import Passwords
from framevory.auth.users import create_user
from framevory.common.ratelimit import KEY_PREFIX
from framevory.config.loader import parse_config
from framevory.config.schema import FramevoryConfig
from framevory.config.secrets import SecretResolver
from framevory.config.urls import redis_url
from framevory.db.engine import create_engine, database_url, session_factory
from framevory.db.migrate import upgrade_database
from framevory.db.models import Base
from integration.support import DEFAULT_PASSWORD, MakeUser


@pytest.fixture(scope="session")
def config() -> FramevoryConfig:
    """Return a configuration whose defaults point at the Compose test services."""
    return parse_config({"schema_version": 1, "instance": {"public_url": "http://testserver"}})


@pytest.fixture(scope="session")
def secrets() -> SecretResolver:
    """Resolve secrets from the FRAMEVORY_SECRET_* variables of the test container."""
    return SecretResolver(Path("/nonexistent-secrets"))


@pytest_asyncio.fixture(scope="session")
async def migrated(config: FramevoryConfig, secrets: SecretResolver) -> None:
    """Apply migrations once per test session."""
    await upgrade_database(config.database, secrets)


@pytest_asyncio.fixture(scope="session")
async def owner_engine(
    config: FramevoryConfig, secrets: SecretResolver, migrated: None
) -> AsyncIterator[AsyncEngine]:
    """Engine for the owner role, used only for fixtures and cleanup."""
    engine = create_engine(database_url(config.database, secrets, owner=True), pool_size=2)
    yield engine
    await engine.dispose()


@pytest_asyncio.fixture(scope="session")
async def app_engine(
    config: FramevoryConfig, secrets: SecretResolver, migrated: None
) -> AsyncIterator[AsyncEngine]:
    """Engine for the restricted application role."""
    engine = create_engine(database_url(config.database, secrets), pool_size=5)
    yield engine
    await engine.dispose()


@pytest_asyncio.fixture(autouse=True)
async def clean_database(owner_engine: AsyncEngine) -> AsyncIterator[None]:
    """Remove all rows after each integration test."""
    yield
    tables = ", ".join(table.name for table in Base.metadata.sorted_tables)
    async with owner_engine.begin() as connection:
        await connection.execute(text(f"TRUNCATE {tables} CASCADE"))


@pytest.fixture(scope="session")
def app_sessions(app_engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    """Session factory for the restricted application role."""
    return session_factory(app_engine)


@pytest_asyncio.fixture
async def redis(config: FramevoryConfig, secrets: SecretResolver) -> AsyncIterator[Redis]:
    """Redis client; rate limit counters are removed after each test."""
    client = Redis.from_url(redis_url(config.redis, secrets))
    yield client
    keys = [key async for key in client.scan_iter(f"{KEY_PREFIX}*")]
    if keys:
        await client.delete(*keys)
    await client.aclose()


@pytest.fixture(scope="session")
def passwords(config: FramevoryConfig) -> Passwords:
    """Password hasher with the configured policy."""
    return Passwords(config.security.min_password_length)


@pytest.fixture
def make_user(app_sessions: async_sessionmaker[AsyncSession], passwords: Passwords) -> MakeUser:
    """Create an active user with a password."""

    async def factory(email: str, password: str = DEFAULT_PASSWORD, *, admin: bool = False) -> User:
        async with app_sessions() as db, db.begin():
            return await create_user(
                db,
                email=email,
                display_name=email.split("@")[0].title(),
                password_hash=passwords.hash(password),
                is_instance_admin=admin,
            )

    return factory
