from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import Connection, text
from sqlalchemy.ext.asyncio import AsyncConnection

from framevory.config.schema import DatabaseConfig
from framevory.config.secrets import SecretResolver
from framevory.db.engine import create_engine, database_url

MIGRATIONS_DIR = Path(__file__).parent / "migrations"
APPEND_ONLY_TABLES = ("audit_events", "usage_events", "usage_records")


def alembic_config(connection: Connection) -> Config:
    """Return an Alembic configuration bound to an open connection."""
    config = Config()
    config.set_main_option("script_location", str(MIGRATIONS_DIR))
    config.attributes["connection"] = connection
    return config


def next_rev_id() -> str:
    """Return the next sequential four-digit revision identifier."""
    existing = list((MIGRATIONS_DIR / "versions").glob("[0-9][0-9][0-9][0-9]_*.py"))
    return f"{len(existing) + 1:04d}"


async def upgrade_database(config: DatabaseConfig, secrets: SecretResolver) -> None:
    """Create or update the application role, apply migrations and grant privileges."""
    engine = create_engine(database_url(config, secrets, owner=True), pool_size=1)
    try:
        async with engine.begin() as connection:
            app_password = secrets.resolve(config.password_ref).get_secret_value()
            await _ensure_app_role(connection, config.user, app_password)
            await connection.run_sync(lambda sync: command.upgrade(alembic_config(sync), "head"))
            await _grant_app_privileges(connection, config.user, config.name)
    finally:
        await engine.dispose()


async def create_revision(config: DatabaseConfig, secrets: SecretResolver, message: str) -> None:
    """Autogenerate a migration revision from the difference between models and database."""
    engine = create_engine(database_url(config, secrets, owner=True), pool_size=1)
    try:
        async with engine.connect() as connection:
            await connection.run_sync(
                lambda sync: command.revision(
                    alembic_config(sync), message=message, autogenerate=True, rev_id=next_rev_id()
                )
            )
    finally:
        await engine.dispose()


async def _ensure_app_role(connection: AsyncConnection, role: str, password: str) -> None:
    """Create the non-privileged login role, or reset its password and attributes."""
    exists = await connection.scalar(
        text("SELECT 1 FROM pg_roles WHERE rolname = :role"), {"role": role}
    )
    verb = "ALTER" if exists else "CREATE"
    statement = await connection.scalar(
        text(
            f"SELECT format('{verb} ROLE %I WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE"
            " NOREPLICATION NOBYPASSRLS PASSWORD %L', CAST(:role AS text), CAST(:pw AS text))"
        ),
        {"role": role, "pw": password},
    )
    await connection.exec_driver_sql(str(statement))


async def _grant_app_privileges(connection: AsyncConnection, role: str, database: str) -> None:
    """Grant data access to the application role while keeping audit tables append-only."""
    statements = [
        f'GRANT CONNECT ON DATABASE "{database}" TO "{role}"',
        f'GRANT USAGE ON SCHEMA public TO "{role}"',
        f'GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO "{role}"',
        f'GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO "{role}"',
        f'REVOKE ALL ON alembic_version FROM "{role}"',
    ]
    statements += [
        f'REVOKE UPDATE, DELETE, TRUNCATE ON {table} FROM "{role}"' for table in APPEND_ONLY_TABLES
    ]
    for statement in statements:
        await connection.exec_driver_sql(statement)
