import argparse
import asyncio
import sys
from collections.abc import AsyncIterator, Callable, Coroutine, Sequence
from contextlib import asynccontextmanager
from typing import Any

from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from framevory.audit.service import AuditLog
from framevory.auth.passwords import Passwords
from framevory.auth.service import AuthService
from framevory.auth.sessions import SessionService
from framevory.auth.users import find_user_by_email
from framevory.common.errors import DomainError
from framevory.common.ratelimit import FailureLimiter
from framevory.config.loader import ConfigError, config_path_from_env, load_config
from framevory.config.schema import FramevoryConfig
from framevory.config.secrets import SecretNotFoundError, SecretResolver
from framevory.config.urls import redis_url
from framevory.db.engine import create_engine, database_url, session_factory
from framevory.db.migrate import create_revision, upgrade_database
from framevory.orgs.service import OrganizationService
from framevory.system.setup import SetupService

Handler = Callable[[argparse.Namespace, FramevoryConfig, SecretResolver], Coroutine[Any, Any, int]]


async def _db_upgrade(
    _: argparse.Namespace, config: FramevoryConfig, secrets: SecretResolver
) -> int:
    """Apply all pending database migrations."""
    await upgrade_database(config.database, secrets)
    print("Database is up to date")
    return 0


async def _db_revision(
    args: argparse.Namespace, config: FramevoryConfig, secrets: SecretResolver
) -> int:
    """Autogenerate a new migration revision."""
    await create_revision(config.database, secrets, args.message)
    return 0


@asynccontextmanager
async def _transaction(
    config: FramevoryConfig, secrets: SecretResolver
) -> AsyncIterator[tuple[AsyncSession, async_sessionmaker[AsyncSession]]]:
    """Open one application-role transaction that commits on success."""
    engine = create_engine(database_url(config.database, secrets), pool_size=2)
    try:
        factory = session_factory(engine)
        async with factory() as db, db.begin():
            yield db, factory
    finally:
        await engine.dispose()


def _link(config: FramevoryConfig, path: str) -> str:
    """Build an absolute link to a page of the web application."""
    return str(config.instance.public_url).rstrip("/") + path


async def _setup_token(
    _: argparse.Namespace, config: FramevoryConfig, secrets: SecretResolver
) -> int:
    """Print a one-time link that opens first-run setup."""
    async with _transaction(config, secrets) as (db, factory):
        audit = AuditLog(factory)
        passwords = Passwords(config.security.min_password_length)
        service = SetupService(passwords, OrganizationService(audit), audit)
        token = await service.create_token(db)
    print(_link(config, f"/setup#token={token}"))
    return 0


async def _reset_password(
    args: argparse.Namespace, config: FramevoryConfig, secrets: SecretResolver
) -> int:
    """Print a single-use password reset link for a user."""
    security = config.security
    redis = Redis.from_url(redis_url(config.redis, secrets))
    try:
        async with _transaction(config, secrets) as (db, factory):
            user = await find_user_by_email(db, args.email)
            if user is None:
                print("error: no user has this email address", file=sys.stderr)
                return 1
            auth = AuthService(
                security,
                SessionService(security),
                Passwords(security.min_password_length),
                FailureLimiter(redis, security.login_window_minutes * 60),
                AuditLog(factory),
            )
            issued = await auth.issue_reset(db, user.id, None)
    finally:
        await redis.aclose()
    print(_link(config, f"/reset-password#token={issued.token}"))
    return 0


def build_parser() -> argparse.ArgumentParser:
    """Build the argument parser for all administration commands."""
    parser = argparse.ArgumentParser(prog="framevory-admin")
    commands = parser.add_subparsers(dest="command", required=True)

    db = commands.add_parser("db", help="Database maintenance")
    db_commands = db.add_subparsers(dest="db_command", required=True)
    db_commands.add_parser("upgrade", help="Apply migrations").set_defaults(handler=_db_upgrade)
    revision = db_commands.add_parser("revision", help="Autogenerate a migration (development)")
    revision.add_argument("-m", "--message", required=True)
    revision.set_defaults(handler=_db_revision)

    commands.add_parser("setup-token", help="Print a one-time first-run setup link").set_defaults(
        handler=_setup_token
    )
    user = commands.add_parser("user", help="User administration")
    user_commands = user.add_subparsers(dest="user_command", required=True)
    reset = user_commands.add_parser("reset-password", help="Print a password reset link")
    reset.add_argument("--email", required=True)
    reset.set_defaults(handler=_reset_password)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Run the framevory-admin command line."""
    args = build_parser().parse_args(argv)
    handler: Handler = args.handler
    try:
        config = load_config(config_path_from_env())
        return asyncio.run(handler(args, config, SecretResolver()))
    except (ConfigError, SecretNotFoundError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    except DomainError as exc:
        print(f"error: {exc.detail or exc.code}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
