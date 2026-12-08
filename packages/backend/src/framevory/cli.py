import argparse
import asyncio
import sys
from collections.abc import AsyncIterator, Callable, Coroutine, Sequence
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import httpx
from pydantic import ValidationError
from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from framevory.ai.registry import AiTask
from framevory.ai.wiring import AiServices, build_ai_services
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
from framevory.search.admin import GOLD_FILE, activate, backfill, evaluate, profile_coverage
from framevory.search.service import QueryEmbedder, SearchService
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
async def _sessions(
    config: FramevoryConfig, secrets: SecretResolver
) -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    """Open a small application-role connection pool for one command."""
    engine = create_engine(database_url(config.database, secrets), pool_size=2)
    try:
        yield session_factory(engine)
    finally:
        await engine.dispose()


@asynccontextmanager
async def _ai_runtime(
    config: FramevoryConfig, secrets: SecretResolver
) -> AsyncIterator[tuple[async_sessionmaker[AsyncSession], AiServices, Redis]]:
    """Open the database, Redis and the AI gateway as the API process does."""
    redis = Redis.from_url(redis_url(config.redis, secrets))
    try:
        async with (
            _sessions(config, secrets) as factory,
            httpx.AsyncClient(follow_redirects=False) as http,
        ):
            key = secrets.resolve(config.security.secret_key_ref).get_secret_value().encode()
            ai = build_ai_services(
                config.ai, secrets, SecretBox(key), factory, AuditLog(factory), redis, http
            )
            yield factory, ai, redis
    finally:
        await redis.aclose()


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
    async with _ai_runtime(config, secrets) as (_, ai, _):
        for task in tasks:
            for result in await ai.gateway.check(task):
                role = "fallback" if result.fallback else "primary"
                outcome = "ok" if result.ok else f"failed {result.error_code}: {result.detail}"
                print(
                    f"{task}	{role}	{result.provider}	{result.model}	"
                    f"{result.latency_ms} ms	{outcome}"
                )
                failures += 0 if result.ok else 1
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


async def _search_profiles(
    _: argparse.Namespace, config: FramevoryConfig, secrets: SecretResolver
) -> int:
    """Print how many descriptions have a current vector in each embedding profile."""
    async with _sessions(config, secrets) as sessions:
        rows = await profile_coverage(sessions, config.ai.embedding_profiles())
    print("profile	model	dimensions	active	configured	vectors	descriptions")
    for row in rows:
        flags = "	".join("yes" if flag else "no" for flag in (row.active, row.configured))
        counts = f"{row.vectors}	{row.descriptions}"
        print(f"{row.name}	{row.model}	{row.dimensions}	{flags}	{counts}")
    return 0


async def _search_backfill(
    args: argparse.Namespace, config: FramevoryConfig, secrets: SecretResolver
) -> int:
    """Queue vectors of one profile for descriptions that lack a current one."""
    async with _sessions(config, secrets) as sessions:
        queued = await backfill(sessions, JobQueue(), config.ai.embedding_profiles(), args.profile)
    print(f"{args.profile}	{queued} queued")
    return 0


async def _search_evaluate(
    args: argparse.Namespace, config: FramevoryConfig, secrets: SecretResolver
) -> int:
    """Print recall and nDCG at 20 of each configured profile for a gold query file."""
    try:
        cases = GOLD_FILE.validate_json(await asyncio.to_thread(Path(args.queries).read_bytes))
    except (OSError, ValidationError) as exc:
        print(f"error: the query file cannot be used: {exc}", file=sys.stderr)
        return 2
    configured = [settings.profile for settings in config.ai.embedding_profiles()]
    if args.profile and args.profile not in configured:
        print("error: no embedding provider is configured for this profile", file=sys.stderr)
        return 1
    async with _ai_runtime(config, secrets) as (sessions, ai, redis):
        service = SearchService(
            config.search, QueryEmbedder(ai.gateway, redis, config.search, configured)
        )
        print("profile	queries	recall@20	ndcg@20	keyword_fallbacks")
        for name in [args.profile] if args.profile else configured:
            result = await evaluate(sessions, service, args.org, cases, name)
            print(
                f"{result.profile}	{result.queries}	{result.recall:.3f}	{result.ndcg:.3f}	"
                f"{result.keyword_queries}"
            )
    return 0


async def _search_activate(
    args: argparse.Namespace, config: FramevoryConfig, secrets: SecretResolver
) -> int:
    """Switch search to the vectors of another profile in one transaction."""
    async with _sessions(config, secrets) as sessions:
        previous = await activate(
            sessions, config.ai.embedding_profiles(), args.profile, force=args.force
        )
    if previous and previous != args.profile:
        print(f"{args.profile} is active; to roll back, activate {previous}")
    else:
        print(f"{args.profile} is active")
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

    search = commands.add_parser("search", help="Search profiles and quality")
    search_commands = search.add_subparsers(dest="search_command", required=True)
    search_commands.add_parser(
        "profiles", help="Show the vector coverage of each embedding profile"
    ).set_defaults(handler=_search_profiles)
    fill = search_commands.add_parser(
        "backfill", help="Queue vectors for descriptions that lack them (uses AI quota)"
    )
    fill.add_argument("--profile", required=True)
    fill.set_defaults(handler=_search_backfill)
    measure = search_commands.add_parser(
        "evaluate", help="Measure recall@20 and nDCG@20 with a gold query file"
    )
    measure.add_argument("--org", required=True, help="Organization slug")
    measure.add_argument(
        "--queries", required=True, help='JSON list of {"query": ..., "relevant": [asset ids]}'
    )
    measure.add_argument("--profile", help="Only this profile")
    measure.set_defaults(handler=_search_evaluate)
    switch = search_commands.add_parser("activate", help="Make search use a profile's vectors")
    switch.add_argument("profile")
    switch.add_argument("--force", action="store_true", help="Activate with missing vectors")
    switch.set_defaults(handler=_search_activate)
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
