import argparse
import asyncio
import sys
from collections.abc import AsyncIterator, Callable, Coroutine, Sequence
from contextlib import asynccontextmanager
from typing import Any

import httpx
from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from framevory.ai.registry import AiTask
from framevory.ai.wiring import build_ai_services
from framevory.assets.models import AssetStatus
from framevory.audit.service import AuditLog
from framevory.auth.passwords import Passwords
from framevory.auth.service import AuthService
from framevory.auth.sessions import SessionService
from framevory.auth.users import find_user_by_email
from framevory.common.crypto import SecretBox
from framevory.common.errors import DomainError
from framevory.common.ratelimit import FailureLimiter
from framevory.config.loader import ConfigError, config_path_from_env, load_config
from framevory.config.schema import FramevoryConfig
from framevory.config.secrets import SecretNotFoundError, SecretResolver
from framevory.config.urls import redis_url
from framevory.db.context import set_request_context, set_worker_context
from framevory.db.engine import create_engine, database_url, session_factory
from framevory.db.migrate import create_revision, upgrade_database
from framevory.jobs.service import JobQueue
from framevory.media.queueing import enqueue_unindexed
from framevory.orgs.models import Organization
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


async def _ai_check(
    args: argparse.Namespace, config: FramevoryConfig, secrets: SecretResolver
) -> int:
    """Send a small request to each instance AI endpoint and report the outcome."""
    tasks = [AiTask(args.task)] if args.task else [t for t in AiTask if config.ai.tasks.get(t)]
    if not tasks:
        print("No AI task is configured")
        return 1
    failures = 0
    redis = Redis.from_url(redis_url(config.redis, secrets))
    engine = create_engine(database_url(config.database, secrets), pool_size=1)
    try:
        async with httpx.AsyncClient(follow_redirects=False) as http:
            factory = session_factory(engine)
            key = secrets.resolve(config.security.secret_key_ref).get_secret_value().encode()
            ai = build_ai_services(
                config.ai, secrets, SecretBox(key), factory, AuditLog(factory), redis, http
            )
            for task in tasks:
                for result in await ai.gateway.check(task):
                    role = "fallback" if result.fallback else "primary"
                    outcome = "ok" if result.ok else f"failed {result.error_code}: {result.detail}"
                    print(
                        f"{task}	{role}	{result.provider}	{result.model}	"
                        f"{result.latency_ms} ms	{outcome}"
                    )
                    failures += 0 if result.ok else 1
    finally:
        await redis.aclose()
        await engine.dispose()
    return 1 if failures else 0


async def _media_reindex(
    args: argparse.Namespace, config: FramevoryConfig, secrets: SecretResolver
) -> int:
    """Queue indexing for assets that wait for it, failed ones too, or every image asset."""
    statuses = [AssetStatus.PENDING]
    if args.failed or args.all:
        statuses.append(AssetStatus.FAILED)
    if args.all:
        statuses.append(AssetStatus.READY)
    async with _transaction(config, secrets) as (db, _):
        await set_request_context(db, instance_admin=True)
        statement = select(Organization.id, Organization.slug).order_by(Organization.slug)
        if args.org:
            statement = statement.where(Organization.slug == args.org)
        organizations = (await db.execute(statement)).all()
    if args.org and not organizations:
        print("error: no organization has this slug", file=sys.stderr)
        return 1
    for tenant_id, slug in organizations:
        async with _transaction(config, secrets) as (db, _):
            await set_worker_context(db, tenant_id)
            queued = await enqueue_unindexed(
                db, JobQueue(), tenant_id, statuses=statuses, force=args.all
            )
        print(f"{slug}	{queued} queued")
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

    ai = commands.add_parser("ai", help="AI provider checks")
    ai_commands = ai.add_subparsers(dest="ai_command", required=True)
    check = ai_commands.add_parser("check", help="Test the configured AI endpoints")
    check.add_argument("--task", choices=[task.value for task in AiTask])
    check.set_defaults(handler=_ai_check)

    media = commands.add_parser("media", help="Media indexing")
    media_commands = media.add_subparsers(dest="media_command", required=True)
    reindex = media_commands.add_parser("reindex", help="Queue indexing of image assets")
    reindex.add_argument("--org", help="Only this organization slug")
    reindex.add_argument("--failed", action="store_true", help="Also retry failed assets")
    reindex.add_argument(
        "--all", action="store_true", help="Index and describe every image again (uses AI quota)"
    )
    reindex.set_defaults(handler=_media_reindex)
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
