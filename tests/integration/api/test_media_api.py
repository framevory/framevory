import io
import json
import math
from collections.abc import AsyncIterator
from contextlib import AsyncExitStack
from pathlib import Path
from typing import Any, cast
from uuid import UUID

import pytest
import pytest_asyncio
import respx
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from PIL import Image
from redis.asyncio import Redis
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncEngine

from framevory.ai.models import UsageEvent
from framevory.cli import build_parser
from framevory.config.schema import AiConfig, FramevoryConfig, LocalRootConfig
from framevory.config.secrets import SecretResolver
from framevory.db.context import set_worker_context
from framevory.jobs.handlers import maintenance_job
from framevory.media.models import Derivative, DerivativeKind, Description, Embedding
from framevory.storage.ports import ObjectNotFoundError
from framevory_api.app import create_app
from framevory_api.services import Services
from integration.support import (
    ClientFactory,
    MakeUser,
    create_org,
    invite_and_join,
    run_jobs,
    sign_in,
    upload_file,
)
from media_files import FORMATS, encode, jpeg, picture, png_bomb

pytestmark = pytest.mark.respx(assert_all_called=False)

OPENAI = "https://api.openai.com/v1"
VISION_REPLY = {
    "description": "A red rectangle and a blue circle on a gray gradient.",
    "objects": ["rectangle", "circle"],
    "actions": [],
    "tags": ["shapes"],
    "colors": ["red", "blue", "gray"],
    "setting": None,
    "visible_text": [],
    "uncertainty": ["The scale is unclear."],
    "language": "en",
}
AI_SETTINGS: dict[str, Any] = {
    "mode": "external",
    "tasks": {
        "vision": {"provider": "openai", "model": "vision-model", "secret_ref": "ai_test"},
        "embedding": {
            "provider": "openai",
            "model": "embed-model",
            "secret_ref": "ai_test",
            "profile": "text-v1",
            "dimensions": 8,
        },
    },
}


@pytest_asyncio.fixture
async def media_app(
    config: FramevoryConfig,
    secrets: SecretResolver,
    migrated: None,
    redis: Redis,
    media_root: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> AsyncIterator[FastAPI]:
    """Run the API with a local root for alpha, hosted AI defaults and immediate purge."""
    monkeypatch.setenv("FRAMEVORY_SECRET_AI_TEST", "instance-key")
    storage = config.storage.model_copy(
        update={
            "local_roots": (
                LocalRootConfig(
                    id="media", display_name="Media", path=str(media_root), organizations=("alpha",)
                ),
            ),
            "deleted_retention_days": 0,
        }
    )
    ai = AiConfig.model_validate(AI_SETTINGS)
    app = create_app(config.model_copy(update={"storage": storage, "ai": ai}), secrets)
    async with app.router.lifespan_context(app):
        yield app


@pytest_asyncio.fixture
async def clients(media_app: FastAPI) -> AsyncIterator[ClientFactory]:
    """Create browser-like clients of the media test application."""
    async with AsyncExitStack() as stack:

        def factory() -> AsyncClient:
            client = AsyncClient(
                transport=ASGITransport(app=media_app), base_url="http://testserver/api/v1/"
            )
            stack.push_async_callback(client.aclose)
            return client

        yield factory


class Provider:
    """The mocked hosted provider with its two routes."""

    def __init__(self, mock: respx.MockRouter) -> None:
        reply = {"content": json.dumps(VISION_REPLY)}
        self.chat = mock.post(f"{OPENAI}/chat/completions").respond(
            json={
                "choices": [{"message": reply}],
                "usage": {"prompt_tokens": 120, "completion_tokens": 40},
            }
        )
        self.embeddings = mock.post(f"{OPENAI}/embeddings").respond(
            json={
                "data": [{"index": 0, "embedding": [3.0, 4.0, 0, 0, 0, 0, 0, 0]}],
                "usage": {"prompt_tokens": 12},
            }
        )


@pytest.fixture
def provider(respx_mock: respx.MockRouter) -> Provider:
    """Mock the hosted provider; any other outgoing request fails the test."""
    return Provider(respx_mock)


async def _member(clients: ClientFactory, make_user: MakeUser, email: str) -> AsyncClient:
    """Create a user and return a signed-in client."""
    await make_user(email)
    client = clients()
    await sign_in(client, email)
    return client


async def _alpha(
    clients: ClientFactory, make_user: MakeUser
) -> tuple[AsyncClient, AsyncClient, AsyncClient, str]:
    """Return alpha's admin, an editor, a viewer and alpha's id."""
    await make_user("root@example.com", admin=True)
    root = clients()
    await sign_in(root, "root@example.com")
    alpha = await create_org(root, "alpha")
    editor = await _member(clients, make_user, "editor@example.com")
    viewer = await _member(clients, make_user, "viewer@example.com")
    await invite_and_join(root, editor, alpha, "editor@example.com", "editor")
    await invite_and_join(root, viewer, alpha, "viewer@example.com", "viewer")
    return root, editor, viewer, alpha


def _services(app: FastAPI) -> Services:
    """Return the application's shared services."""
    return cast("Services", app.state.services)


async def _assets(client: AsyncClient, org_id: str) -> dict[str, dict[str, Any]]:
    """Return the organization's assets by name."""
    page = (await client.get(f"orgs/{org_id}/assets", params={"limit": 200})).json()
    return {item["name"]: item for item in page["items"]}


def _path(url: str) -> str:
    """Turn an absolute API address into a path relative to the client base address."""
    return url.removeprefix("/api/v1/")


async def _count(engine: AsyncEngine, model: type[Any]) -> int:
    """Count the rows of a table with the owner role."""
    async with engine.connect() as connection:
        return int(await connection.scalar(select(func.count()).select_from(model)) or 0)


async def _upload(client: AsyncClient, org_id: str, name: str, data: bytes, key: str) -> str:
    """Upload a file and return its upload id."""
    upload = await upload_file(client, org_id, name, data, key=key)
    return str(upload["id"])


async def test_representative_uploads_are_indexed_and_described(
    media_app: FastAPI,
    clients: ClientFactory,
    make_user: MakeUser,
    provider: Provider,
    owner_engine: AsyncEngine,
) -> None:
    """Every supported format gets derivatives, metadata, a description and a vector."""
    _, editor, viewer, alpha = await _alpha(clients, make_user)
    for index, (name, (_, build)) in enumerate(sorted(FORMATS.items())):
        await _upload(editor, alpha, name, build(), f"format-key-{index:04d}")
    await run_jobs(media_app)
    assets = await _assets(viewer, alpha)
    assert {
        name: (item["status"], item["error_code"]) for name, item in assets.items()
    } == dict.fromkeys(FORMATS, ("ready", None))
    for name, item in assets.items():
        assert (item["media_type"], item["width"] > 0) == (FORMATS[name][0], True)
        thumbnail = await viewer.get(_path(item["thumbnail_url"]))
        assert thumbnail.status_code == 200, name
        assert thumbnail.headers["content-type"] == "image/jpeg"
        assert thumbnail.headers["cache-control"] == "private, max-age=31536000, immutable"
        assert Image.open(io.BytesIO(thumbnail.content)).format == "JPEG"
    detail = (await viewer.get(f"orgs/{alpha}/assets/{assets['photo.jpg']['id']}")).json()
    assert detail["description"]["objects"] == ["rectangle", "circle"]
    assert detail["description"]["provider"] == "openai"
    assert (detail["latitude"], detail["orientation"]) == (None, None)
    assert provider.chat.call_count == len(FORMATS)
    assert provider.embeddings.call_count == len(FORMATS)
    request = json.loads(provider.chat.calls.last.request.content)
    user = request["messages"][-1]["content"]
    assert any(
        part.get("image_url", {}).get("url", "").startswith("data:image/jpeg") for part in user
    )
    async with owner_engine.connect() as connection:
        vectors = (await connection.scalars(select(Embedding.vector))).all()
    assert len(vectors) == len(FORMATS)
    assert all(math.isclose(math.hypot(*vector), 1.0) for vector in vectors)


async def test_retries_create_no_duplicates(
    media_app: FastAPI,
    clients: ClientFactory,
    make_user: MakeUser,
    provider: Provider,
    owner_engine: AsyncEngine,
) -> None:
    """Delivering every media job again changes no rows and calls no provider twice."""
    _, editor, _, alpha = await _alpha(clients, make_user)
    await _upload(editor, alpha, "photo.jpg", jpeg(), "retry-key-0001")
    await run_jobs(media_app)
    tables = (Derivative, Description, Embedding, UsageEvent)
    before = [await _count(owner_engine, table) for table in tables]
    assert before == [2, 1, 1, 2]
    async with owner_engine.begin() as connection:
        await connection.execute(
            text(
                "UPDATE jobs SET state = 'pending', attempt = 0, finished_at = NULL,"
                " run_after = now() WHERE kind LIKE 'asset.%'"
            )
        )
    assert await run_jobs(media_app) == 3
    assert [await _count(owner_engine, table) for table in tables] == before
    assert (provider.chat.call_count, provider.embeddings.call_count) == (1, 1)
    assert len(await _assets(editor, alpha)) == 1


async def test_corrupt_media_fails_safely(
    media_app: FastAPI, clients: ClientFactory, make_user: MakeUser, provider: Provider
) -> None:
    """Damaged and oversized files fail with a code, keep no derivatives and reach no provider."""
    root, editor, viewer, alpha = await _alpha(clients, make_user)
    await _upload(editor, alpha, "broken.jpg", jpeg()[:700], "corrupt-key-01")
    await _upload(editor, alpha, "bomb.png", png_bomb(), "corrupt-key-02")
    await run_jobs(media_app)
    assets = await _assets(editor, alpha)
    assert {name: (item["status"], item["error_code"]) for name, item in assets.items()} == {
        "broken.jpg": ("failed", "media_corrupt"),
        "bomb.png": ("failed", "media_too_large"),
    }
    assert (await editor.get(f"orgs/{alpha}/home")).json()["failed_count"] == 2
    assert (await viewer.get(f"orgs/{alpha}/home")).json()["failed_count"] == 0
    broken = assets["broken.jpg"]
    assert broken["thumbnail_url"] is None
    missing = await editor.get(f"orgs/{alpha}/assets/{broken['id']}/thumbnail")
    assert (missing.status_code, missing.json()["code"]) == (404, "derivative_not_ready")
    jobs = (await root.get(f"orgs/{alpha}/jobs")).json()["items"]
    failed = [(job["kind"], job["state"]) for job in jobs if job["kind"] == "asset.index"]
    assert failed == [("asset.index", "failed")] * 2
    services = _services(media_app)
    with pytest.raises(ObjectNotFoundError):
        await services.managed.bucket.head(
            services.managed.derivative_key(UUID(alpha), UUID(broken["id"]), "thumbnail")
        )
    assert provider.chat.call_count == 0


async def test_local_files_are_indexed_with_their_folder(
    media_app: FastAPI,
    clients: ClientFactory,
    make_user: MakeUser,
    provider: Provider,
    media_root: Path,
) -> None:
    """Synced files get their capture time, keep no location by default and reindex on change."""
    root, editor, _, alpha = await _alpha(clients, make_user)
    folder = media_root / "trips" / "2024"
    folder.mkdir(parents=True)
    photo = folder / "beach.jpg"
    photo.write_bytes(jpeg(taken="2024:06:01 14:30:00", offset="+02:00", gps=(41.38, 2.17)))
    source = await root.post(
        f"orgs/{alpha}/sources", json={"kind": "local", "name": "Archive", "root_id": "media"}
    )
    assert source.status_code == 201
    await run_jobs(media_app)
    beach = (await _assets(editor, alpha))["beach.jpg"]
    assert (beach["status"], beach["captured_at"]) == ("ready", "2024-06-01T12:30:00Z")
    detail = (await editor.get(f"orgs/{alpha}/assets/{beach['id']}")).json()
    assert (detail["latitude"], detail["longitude"]) == (None, None)
    prompt = json.loads(provider.chat.calls.last.request.content)["messages"][-1]["content"]
    context = next(part["text"] for part in prompt if part.get("type") == "text")
    assert "file_name: beach.jpg" in context
    assert "folder: trips/2024" in context

    photo.write_bytes(jpeg(picture(640, 480)))
    assert (await root.post(f"orgs/{alpha}/sources/{source.json()['id']}/sync")).status_code == 202
    await run_jobs(media_app)
    changed = (await _assets(editor, alpha))["beach.jpg"]
    assert (changed["status"], changed["width"], changed["captured_at"]) == ("ready", 640, None)
    assert changed["thumbnail_url"] != beach["thumbnail_url"]
    assert provider.chat.call_count == 2


async def test_duplicates_are_suggested_and_never_deleted(
    media_app: FastAPI, clients: ClientFactory, make_user: MakeUser, provider: Provider
) -> None:
    """Identical and similar pictures become candidates that editors dismiss."""
    _, editor, viewer, alpha = await _alpha(clients, make_user)
    original = jpeg(picture(800, 600))
    await _upload(editor, alpha, "a.jpg", original, "dup-key-00001")
    await _upload(editor, alpha, "b.jpg", original, "dup-key-00002")
    await _upload(editor, alpha, "c.jpg", jpeg(picture(400, 300), quality=60), "dup-key-00003")
    other = picture(800, 600).transpose(Image.Transpose.ROTATE_180)
    await _upload(editor, alpha, "d.png", encode(other, "PNG"), "dup-key-00004")
    await _upload(
        editor,
        alpha,
        "blue.png",
        encode(Image.new("RGB", (64, 48), "blue"), "PNG"),
        "dup-key-00005",
    )
    await _upload(
        editor,
        alpha,
        "green.png",
        encode(Image.new("RGB", (64, 48), "green"), "PNG"),
        "dup-key-00006",
    )
    await run_jobs(media_app)
    page = (await viewer.get(f"orgs/{alpha}/duplicates")).json()
    pairs = {
        (item["kind"], frozenset((item["first"]["name"], item["second"]["name"])))
        for item in page["items"]
    }
    assert pairs == {
        ("exact", frozenset({"a.jpg", "b.jpg"})),
        ("similar", frozenset({"a.jpg", "c.jpg"})),
        ("similar", frozenset({"b.jpg", "c.jpg"})),
    }
    exact = next(item for item in page["items"] if item["kind"] == "exact")
    assert exact["first"]["thumbnail_url"] is not None
    denied = await viewer.post(f"orgs/{alpha}/duplicates/{exact['id']}/dismiss")
    assert denied.status_code == 403
    assert (await editor.post(f"orgs/{alpha}/duplicates/{exact['id']}/dismiss")).status_code == 204
    remaining = (await editor.get(f"orgs/{alpha}/duplicates")).json()["items"]
    assert exact["id"] not in {item["id"] for item in remaining}
    assert len(await _assets(editor, alpha)) == 6

    a_id = (await _assets(editor, alpha))["a.jpg"]["id"]
    assert (await editor.post(f"orgs/{alpha}/assets/{a_id}/reindex")).status_code == 202
    await run_jobs(media_app)
    again = (await editor.get(f"orgs/{alpha}/duplicates")).json()["items"]
    assert exact["id"] not in {item["id"] for item in again}
    assert len(again) == 2


async def test_reindex_and_derivatives_follow_access_rules(
    media_app: FastAPI, clients: ClientFactory, make_user: MakeUser, provider: Provider
) -> None:
    """Viewers read, editors reindex, other organizations and anonymous users see nothing."""
    root, editor, viewer, alpha = await _alpha(clients, make_user)
    await _upload(editor, alpha, "photo.jpg", jpeg(), "access-key-0001")
    await run_jobs(media_app)
    asset = (await _assets(viewer, alpha))["photo.jpg"]
    url = _path(asset["thumbnail_url"])
    first = await viewer.get(url)
    cached = await viewer.get(url, headers={"If-None-Match": first.headers["etag"]})
    assert cached.status_code == 304
    unversioned = await viewer.get(f"orgs/{alpha}/assets/{asset['id']}/preview")
    assert unversioned.headers["cache-control"] == "private, no-cache"
    assert unversioned.headers["content-security-policy"] == "default-src 'none'; sandbox"

    beta = await create_org(root, "beta")
    outsider = await _member(clients, make_user, "outsider@example.com")
    await invite_and_join(root, outsider, beta, "outsider@example.com", "admin")
    assert (await outsider.get(url)).status_code == 404
    assert (await outsider.get(f"orgs/{beta}/duplicates")).json()["items"] == []
    assert (await clients().get(url)).status_code == 401

    reindex = f"orgs/{alpha}/assets/{asset['id']}/reindex"
    assert (await viewer.post(reindex)).status_code == 403
    response = await editor.post(reindex)
    assert (response.status_code, response.json()["status"]) == (202, "pending")
    await run_jobs(media_app)
    assert (provider.chat.call_count, provider.embeddings.call_count) == (2, 2)
    audit = (await root.get(f"orgs/{alpha}/audit")).json()["items"]
    assert any(event["action"] == "asset.reindex" for event in audit)


async def test_derivatives_are_removed_with_their_assets(
    media_app: FastAPI,
    clients: ClientFactory,
    make_user: MakeUser,
    provider: Provider,
    media_root: Path,
) -> None:
    """Purged uploads and removed sources leave no derivatives in storage."""
    root, editor, _, alpha = await _alpha(clients, make_user)
    services = _services(media_app)
    await _upload(editor, alpha, "photo.jpg", jpeg(), "purge-key-00001")
    (media_root / "local.jpg").write_bytes(jpeg(picture(200, 100)))
    source = await root.post(
        f"orgs/{alpha}/sources", json={"kind": "local", "name": "Archive", "root_id": "media"}
    )
    await run_jobs(media_app)
    assets = await _assets(editor, alpha)
    keys = [
        services.managed.derivative_key(UUID(alpha), UUID(assets[name]["id"]), kind)
        for name in ("photo.jpg", "local.jpg")
        for kind in DerivativeKind
        if kind != DerivativeKind.PROXY
    ]
    for key in keys:
        await services.managed.bucket.head(key)

    assert (
        await editor.delete(f"orgs/{alpha}/assets/{assets['photo.jpg']['id']}")
    ).status_code == 204
    assert (await root.delete(f"orgs/{alpha}/sources/{source.json()['id']}")).status_code == 204
    async with services.session_factory() as db, db.begin():
        await set_worker_context(db)
        await services.jobs.enqueue(db, maintenance_job("assets.purge"))
    await run_jobs(media_app)
    for key in keys:
        with pytest.raises(ObjectNotFoundError):
            await services.managed.bucket.head(key)


async def test_reindex_command_queues_assets_without_jobs(
    media_app: FastAPI,
    clients: ClientFactory,
    make_user: MakeUser,
    provider: Provider,
    owner_engine: AsyncEngine,
    secrets: SecretResolver,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Assets left pending, as after an upgrade, are queued once and not described twice."""
    _, editor, _, alpha = await _alpha(clients, make_user)
    await _upload(editor, alpha, "photo.jpg", jpeg(), "command-key-001")
    await run_jobs(media_app)
    async with owner_engine.begin() as connection:
        await connection.execute(text("DELETE FROM jobs WHERE kind LIKE 'asset.%'"))
        await connection.execute(text("UPDATE assets SET status = 'pending'"))
    args = build_parser().parse_args(["media", "reindex", "--org", "alpha"])
    assert await args.handler(args, _services(media_app).config, secrets) == 0
    assert capsys.readouterr().out.split() == ["alpha", "1", "queued"]
    await run_jobs(media_app)
    assert (await _assets(editor, alpha))["photo.jpg"]["status"] == "ready"
    assert provider.chat.call_count == 1
    missing = build_parser().parse_args(["media", "reindex", "--org", "nobody"])
    assert await missing.handler(missing, _services(media_app).config, secrets) == 1
