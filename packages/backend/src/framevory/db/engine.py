from sqlalchemy.engine import URL
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from framevory.config.schema import DatabaseConfig
from framevory.config.secrets import SecretResolver
from framevory.db.models import Base


def database_url(config: DatabaseConfig, secrets: SecretResolver, *, owner: bool = False) -> URL:
    """Build the asyncpg URL for the application role or the owner role."""
    user = config.owner_user if owner else config.user
    password_ref = config.owner_password_ref if owner else config.password_ref
    return URL.create(
        "postgresql+asyncpg",
        username=user,
        password=secrets.resolve(password_ref).get_secret_value(),
        host=config.host,
        port=config.port,
        database=config.name,
    )


def create_engine(url: URL, *, pool_size: int = 10) -> AsyncEngine:
    """Create an async engine that never logs statements or their parameters."""
    return create_async_engine(
        url, pool_size=pool_size, pool_pre_ping=True, echo=False, hide_parameters=True
    )


def session_factory(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    """Return a session factory for all models that keeps objects usable after commit."""
    Base.registry.configure()
    return async_sessionmaker(engine, expire_on_commit=False)
