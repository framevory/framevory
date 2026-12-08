import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, cast

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine

from fake_ai import FakeProvider, scene
from framevory.cli import build_parser
from framevory.common.errors import ConflictError, NotFoundError
from framevory.config.schema import AiConfig, FramevoryConfig
from framevory.config.secrets import SecretResolver
from framevory.media.models import Embedding, EmbeddingProfile
from framevory_api.app import create_app
from framevory_api.services import Services
from integration.search_support import (
    SEARCH_AI_SETTINGS,
    add_library,
    alpha_members,
    names,
    search,
)
from integration.support import ClientFactory, MakeUser, run_jobs, sign_in, upload_file
from media_files import jpeg

pytestmark = pytest.mark.respx(assert_all_called=False)

NEXT_PROFILE = {
    "provider": "openai",
    "model": "embed-model-2",
    "secret_ref": "ai_test",
    "profile": "words-v2",
    "dimensions": 128,
}


@asynccontextmanager
async def _running(config: FramevoryConfig, secrets: SecretResolver) -> AsyncIterator[FastAPI]:
    """Run another API process with a different configuration."""
    app = create_app(config, secrets)
    async with app.router.lifespan_context(app):
        yield app


async def _cli(
    capsys: pytest.CaptureFixture[str],
    config: FramevoryConfig,
    secrets: SecretResolver,
    *argv: str,
) -> list[list[str]]:
    """Run a framevory-admin command and return its output as rows of fields."""
    capsys.readouterr()
    args = build_parser().parse_args(list(argv))
    assert await args.handler(args, config, secrets) == 0
    return [line.split("\t") for line in capsys.readouterr().out.splitlines()]


async def _counts(engine: AsyncEngine) -> dict[str, tuple[bool, int]]:
    """Return whether each profile is active and how many vectors it has."""
    async with engine.connect() as connection:
        profiles = (await connection.execute(select(EmbeddingProfile))).all()
        vectors = (await connection.execute(select(Embedding.profile_id))).scalars().all()
    return {
        profile.name: (profile.active, sum(1 for item in vectors if item == profile.id))
        for profile in profiles
    }


async def test_a_new_profile_is_filled_measured_activated_and_rolled_back(
    search_app: FastAPI,
    search_clients: ClientFactory,
    make_user: MakeUser,
    fake_provider: FakeProvider,
    secrets: SecretResolver,
    owner_engine: AsyncEngine,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Dual-write and backfill fill the candidate; activation needs full coverage and reverts."""
    root, viewer, alpha = await alpha_members(search_clients, make_user)
    await add_library(search_app, root, alpha)
    assert await _counts(owner_engine) == {"words-v1": (True, 3)}

    base = cast("Services", search_app.state.services).config
    ai = AiConfig.model_validate({**SEARCH_AI_SETTINGS, "embedding_next": NEXT_PROFILE})
    config = base.model_copy(update={"ai": ai})
    async with _running(config, secrets) as app:
        client = AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver/api/v1/")
        async with client:
            await sign_in(client, "root@example.com")
            await upload_file(client, alpha, "night-drive.jpg", jpeg(scene("red")), key="next-0001")
            await run_jobs(app)
            assert await _counts(owner_engine) == {"words-v1": (True, 4), "words-v2": (False, 1)}
            profiles = await _cli(capsys, config, secrets, "search", "profiles")
            assert profiles[1:] == [
                ["words-v1", "embed-model", "256", "yes", "yes", "4", "4"],
                ["words-v2", "embed-model-2", "128", "no", "yes", "1", "4"],
            ]
            with pytest.raises(ConflictError, match="1 of 4"):
                await _cli(capsys, config, secrets, "search", "activate", "words-v2")
            with pytest.raises(NotFoundError):
                await _cli(capsys, config, secrets, "search", "backfill", "--profile", "other")

            filled = await _cli(
                capsys, config, secrets, "search", "backfill", "--profile", "words-v2"
            )
            assert filled == [["words-v2", "3 queued"]]
            await run_jobs(app)
            assert await _counts(owner_engine) == {"words-v1": (True, 4), "words-v2": (False, 4)}

            cars = [hit["asset_id"] for hit in (await search(client, alpha, "car"))["hits"]]
            beach = (await search(client, alpha, "beach"))["hits"][0]["asset_id"]
            gold: list[dict[str, Any]] = [
                {"query": "red car", "relevant": cars},
                {"query": "sandy beach", "relevant": [beach]},
            ]
            queries = tmp_path / "gold.json"
            queries.write_text(json.dumps(gold))
            measured = await _cli(
                capsys,
                config,
                secrets,
                "search",
                "evaluate",
                "--org",
                "alpha",
                "--queries",
                str(queries),
            )
            assert measured[1:] == [
                ["words-v1", "2", "1.000", "1.000", "0"],
                ["words-v2", "2", "1.000", "1.000", "0"],
            ]

            switched = await _cli(capsys, config, secrets, "search", "activate", "words-v2")
            assert switched == [["words-v2 is active; to roll back, activate words-v1"]]
            assert await _counts(owner_engine) == {"words-v1": (False, 4), "words-v2": (True, 4)}
            calls = fake_provider.embeddings.call_count
            vehicle = await search(client, alpha, "red vehicle")
            assert set(names(vehicle)) == {"IMG_0001.jpg", "night-drive.jpg"}
            request = json.loads(fake_provider.embeddings.calls.last.request.content)
            assert (fake_provider.embeddings.call_count, request["dimensions"]) == (calls + 1, 128)

            await _cli(capsys, config, secrets, "search", "activate", "words-v1")
            assert await _counts(owner_engine) == {"words-v1": (True, 4), "words-v2": (False, 4)}
    assert names(await search(viewer, alpha, "red vehicle"))
