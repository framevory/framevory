import argparse
import asyncio
import sys
from collections.abc import Callable, Coroutine, Sequence
from typing import Any

from framevory.config.loader import ConfigError, config_path_from_env, load_config
from framevory.config.schema import FramevoryConfig
from framevory.config.secrets import SecretNotFoundError, SecretResolver
from framevory.db.migrate import create_revision, upgrade_database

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


if __name__ == "__main__":
    sys.exit(main())
