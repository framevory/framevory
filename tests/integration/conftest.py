from collections.abc import AsyncIterator
from pathlib import Path

import pytest
import pytest_asyncio
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from framevory.config.loader import parse_config
from framevory.config.schema import FramevoryConfig
from framevory.config.secrets import SecretResolver
from framevory.db.engine import create_engine, database_url
from framevory.db.migrate import upgrade_database
from framevory.db.models import Base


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
