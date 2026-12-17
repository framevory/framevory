import argparse
import io
import json
import sys
from pathlib import Path

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from framevory import cli
from framevory.auth.models import User
from framevory.common.errors import InvalidInputError
from framevory.config.schema import FramevoryConfig
from framevory.config.secrets import SecretResolver
from framevory.db.context import set_request_context
from framevory.orgs.models import Organization
from integration.support import DEFAULT_PASSWORD


def arguments(**values: object) -> argparse.Namespace:
    """Return parsed setup admin arguments."""
    return cli.build_parser().parse_args(
        ["setup", "admin", "--password-stdin"]
        + [item for key, value in values.items() for item in (f"--{key}", str(value))]
    )


async def test_setup_admin_creates_the_first_admin_once(
    config: FramevoryConfig,
    secrets: SecretResolver,
    app_sessions: async_sessionmaker[AsyncSession],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """The first run creates the admin and organization; later runs exit with 3."""
    details = tmp_path / "admin.json"
    details.write_text(
        json.dumps({"email": "owner@example.com", "name": "Owner", "organization": "Demo Studio"}),
        encoding="utf-8",
    )
    monkeypatch.setattr(sys, "stdin", io.StringIO(f"{DEFAULT_PASSWORD}\n"))

    code = await cli._setup_admin(
        cli.build_parser().parse_args(
            ["setup", "admin", "--from", str(details), "--password-stdin"]
        ),
        config,
        secrets,
    )

    assert code == 0
    async with app_sessions() as db, db.begin():
        await set_request_context(db, instance_admin=True)
        user = await db.scalar(select(User).where(User.email == "owner@example.com"))
        organization = await db.scalar(select(Organization))
    assert user is not None
    assert user.is_instance_admin
    assert organization is not None
    assert organization.slug == "demo-studio"
    assert DEFAULT_PASSWORD not in capsys.readouterr().out

    monkeypatch.setattr(sys, "stdin", io.StringIO(f"{DEFAULT_PASSWORD}\n"))
    again = await cli._setup_admin(
        arguments(email="other@example.com", name="Other", organization="Other"), config, secrets
    )

    assert again == cli.EXIT_SETUP_DONE
    assert await cli._setup_token(arguments(), config, secrets) == cli.EXIT_SETUP_DONE


async def test_setup_admin_needs_details_and_a_valid_password(
    config: FramevoryConfig, secrets: SecretResolver, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Missing details stop with 2; a short password is refused without an admin."""
    assert await cli._setup_admin(arguments(email="a@example.com"), config, secrets) == 2

    monkeypatch.setattr(sys, "stdin", io.StringIO("short\n"))
    with pytest.raises(InvalidInputError):
        await cli._setup_admin(
            arguments(email="a@example.com", name="A", organization="A", slug="a-team"),
            config,
            secrets,
        )

    monkeypatch.setattr(sys, "stdin", io.StringIO(f"{DEFAULT_PASSWORD}\n"))
    created = await cli._setup_admin(
        arguments(email="a@example.com", name="A", organization="A", slug="a-team"),
        config,
        secrets,
    )
    assert created == 0
