import asyncio
import io
import json
import os
import sys
from collections.abc import AsyncIterator
from contextlib import AsyncExitStack
from pathlib import Path
from typing import Any, cast
from uuid import UUID

import httpx
import pytest
import pytest_asyncio
import respx
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from PIL import Image
from redis.asyncio import Redis
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncEngine

from framevory.config.schema import AiConfig, FramevoryConfig, LocalRootConfig
from framevory.config.secrets import SecretResolver
from framevory.db.context import set_worker_context
from framevory.jobs.handlers import HandlerContext, build_handlers
from framevory.jobs.runner import JobRunner
from framevory.media.models import Embedding, SegmentEmbedding
from framevory.media.sandbox import run_confined
from framevory.media.video import VideoProcessor
from framevory.media.video_protocol import VideoProbe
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
from video_files import video

pytestmark = [
    pytest.mark.respx(assert_all_called=False),
    pytest.mark.skipif(sys.platform != "linux", reason="the decoder sandbox needs Linux"),
]

OPENAI = "https://api.openai.com/v1"
VISION_REPLY = {
    "description": "A flat red wall with a small white square. It looks like a test card.",
    "objects": ["wall", "square"],
    "actions": [],
    "tags": ["test card"],
    "colors": ["red", "white"],
    "setting": "studio",
    "visible_text": [],
    "uncertainty": [],
    "language": "en",
}
TRANSCRIPT = {
    "language": "english",
    "duration": 8.0,
    "segments": [
        {"start": 0.5, "end": 2.0, "text": "Hello from the lighthouse."},
        {"start": 2.5, "end": 4.0, "text": "The beam turns at night."},
    ],
}
AI_SETTINGS: dict[str, Any] = {
    "mode": "external",
    "tasks": {
        "vision": {"provider": "openai", "model": "vision-model", "secret_ref": "ai_test"},
        "transcription": {"provider": "openai", "model": "whisper-1", "secret_ref": "ai_test"},
        "embedding": {
            "provider": "openai",
            "model": "embed-model",
            "secret_ref": "ai_test",
            "profile": "text-v1",
            "dimensions": 8,
        },
    },
}
SLEEPER = "import os, sys, time; open(sys.argv[1], 'w').write(str(os.getpid())); time.sleep(60)"


@pytest_asyncio.fixture
async def video_app(
    config: FramevoryConfig,
    secrets: SecretResolver,
    migrated: None,
    redis: Redis,
    media_root: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> AsyncIterator[FastAPI]:
    """Run the API with hosted AI defaults and a private folder for decoder work."""
    monkeypatch.setenv("FRAMEVORY_SECRET_AI_TEST", "instance-key")
    storage = config.storage.model_copy(
        update={
            "local_roots": (
                LocalRootConfig(
                    id="media", display_name="Media", path=str(media_root), organizations=("alpha",)
                ),
            )
        }
    )
    work = tmp_path / "work"
    work.mkdir()
    media = config.media.model_copy(update={"temp_dir": str(work)})
    ai = AiConfig.model_validate(AI_SETTINGS)
    app = create_app(
        config.model_copy(update={"storage": storage, "ai": ai, "media": media}), secrets
    )
    async with app.router.lifespan_context(app):
        yield app


@pytest_asyncio.fixture
async def clients(video_app: FastAPI) -> AsyncIterator[ClientFactory]:
    """Create browser-like clients of the video test application."""
    async with AsyncExitStack() as stack:

        def factory() -> AsyncClient:
            client = AsyncClient(
                transport=ASGITransport(app=video_app), base_url="http://testserver/api/v1/"
            )
            stack.push_async_callback(client.aclose)
            return client

        yield factory


def _vectors(request: httpx.Request) -> httpx.Response:
    """Return one vector per input text."""
    inputs = json.loads(request.content)["input"]
    count = len(inputs) if isinstance(inputs, list) else 1
    data = [
        {"index": index, "embedding": [3.0, 4.0, 0, 0, 0, 0, 0, float(index)]}
        for index in range(count)
    ]
    return httpx.Response(200, json={"data": data, "usage": {"prompt_tokens": 12}})


class Provider:
    """The mocked hosted provider with vision, transcription and embedding routes."""

    def __init__(self, mock: respx.MockRouter) -> None:
        self.chat = mock.post(f"{OPENAI}/chat/completions").respond(
            json={
                "choices": [{"message": {"content": json.dumps(VISION_REPLY)}}],
                "usage": {"prompt_tokens": 120, "completion_tokens": 40},
            }
        )
        self.transcriptions = mock.post(f"{OPENAI}/audio/transcriptions").respond(json=TRANSCRIPT)
        self.embeddings = mock.post(f"{OPENAI}/embeddings").mock(side_effect=_vectors)


@pytest.fixture
def provider(respx_mock: respx.MockRouter) -> Provider:
    """Mock the hosted provider; any other outgoing request fails the test."""
    return Provider(respx_mock)


def _services(app: FastAPI) -> Services:
    """Return the application's shared services."""
    return cast("Services", app.state.services)


def _path(url: str) -> str:
    """Turn an absolute API address into a path relative to the client base address."""
    return url.removeprefix("/api/v1/")


async def _alpha(
    clients: ClientFactory, make_user: MakeUser
) -> tuple[AsyncClient, AsyncClient, str]:
    """Return alpha's admin, an editor and alpha's id."""
    await make_user("root@example.com", admin=True)
    root = clients()
    await sign_in(root, "root@example.com")
    alpha = await create_org(root, "alpha")
    await make_user("editor@example.com")
    editor = clients()
    await sign_in(editor, "editor@example.com")
    await invite_and_join(root, editor, alpha, "editor@example.com", "editor")
    return root, editor, alpha


async def _asset(client: AsyncClient, org_id: str, name: str) -> dict[str, Any]:
    """Return the detail of the organization's asset with a name."""
    page = (await client.get(f"orgs/{org_id}/assets", params={"limit": 200})).json()
    item = next(item for item in page["items"] if item["name"] == name)
    return cast("dict[str, Any]", (await client.get(f"orgs/{org_id}/assets/{item['id']}")).json())


def _pid(marker: Path) -> int | None:
    """Return the process id the sleeping child wrote, once it is there."""
    content = marker.read_text() if marker.exists() else ""
    return int(content) if content else None


def _entries(folder: Path) -> list[str]:
    """List the names in a folder."""
    return sorted(path.name for path in folder.iterdir())


async def _take_one(services: Services) -> UUID:
    """Reserve the only due job and return its id."""
    async with services.session_factory() as db, db.begin():
        await set_worker_context(db)
        due = await services.jobs.take_due(db)
    assert len(due) == 1
    return due[0].id


async def _count(engine: AsyncEngine, model: type[Any]) -> int:
    """Count the rows of a table with the owner role."""
    async with engine.connect() as connection:
        return int(await connection.scalar(select(func.count()).select_from(model)) or 0)


async def test_spoken_video_gets_scenes_speech_and_a_playable_preview(
    video_app: FastAPI,
    clients: ClientFactory,
    make_user: MakeUser,
    provider: Provider,
    owner_engine: AsyncEngine,
) -> None:
    """A video gets captioned scenes, timed speech, vectors and a preview played in ranges."""
    _, editor, alpha = await _alpha(clients, make_user)
    await upload_file(editor, alpha, "talk.mp4", video(seconds=8, cut_at=3), key="video-key-0001")
    await run_jobs(video_app)
    detail = await _asset(editor, alpha, "talk.mp4")
    assert (detail["status"], detail["media_type"]) == ("ready", "video/mp4")
    assert 7900 <= detail["duration_ms"] <= 8200
    assert (detail["width"], detail["height"]) == (320, 240)
    assert detail["video"]["transcript_status"] == "done"
    assert detail["video"]["transcript_language"] == "english"
    assert detail["description"]["objects"] == ["wall", "square"]
    asset_id = detail["id"]
    segments = (await editor.get(f"orgs/{alpha}/assets/{asset_id}/segments")).json()
    scenes = [item for item in segments if item["kind"] == "scene"]
    speech = [item for item in segments if item["kind"] == "speech"]
    assert scenes[0]["start_ms"] == 0
    assert abs(scenes[1]["start_ms"] - 3000) <= 500
    assert scenes[-1]["end_ms"] <= detail["duration_ms"]
    assert scenes[0]["description"] == VISION_REPLY["description"]
    assert [(item["start_ms"], item["end_ms"]) for item in speech] == [(500, 4000)]
    assert speech[0]["text"] == "Hello from the lighthouse. The beam turns at night."
    keyframe = await editor.get(_path(scenes[0]["keyframe_url"]))
    assert keyframe.headers["content-type"] == "image/jpeg"
    assert Image.open(io.BytesIO(keyframe.content)).format == "JPEG"
    assert provider.chat.call_count == len(scenes)
    assert provider.transcriptions.call_count == 1
    assert b'filename="audio-0000.ogg"' in provider.transcriptions.calls.last.request.content
    assert await _count(owner_engine, Embedding) == 1
    assert await _count(owner_engine, SegmentEmbedding) == len(scenes) + len(speech)

    proxy = await editor.get(_path(detail["proxy_url"]))
    assert (proxy.status_code, proxy.headers["content-type"]) == (200, "video/mp4")
    assert proxy.headers["accept-ranges"] == "bytes"
    size = len(proxy.content)
    part = await editor.get(_path(detail["proxy_url"]), headers={"Range": "bytes=0-99"})
    assert (part.status_code, len(part.content)) == (206, 100)
    assert part.headers["content-range"] == f"bytes 0-99/{size}"
    assert part.content == proxy.content[:100]
    outside = await editor.get(_path(detail["proxy_url"]), headers={"Range": f"bytes={size}-"})
    assert outside.status_code == 416

    services = _services(video_app)
    prefix = services.managed.derivatives_prefix(UUID(alpha), UUID(asset_id))
    keys = [key async for key, _, _, _ in services.managed.bucket.iter_keys(prefix)]
    assert not [key for key in keys if "/audio/" in key]
    assert len([key for key in keys if "/keyframes/" in key]) == len(scenes)


async def test_videos_without_speech_are_not_transcribed(
    video_app: FastAPI, clients: ClientFactory, make_user: MakeUser, provider: Provider
) -> None:
    """A video without audio and one with a silent track never reach the speech provider."""
    _, editor, alpha = await _alpha(clients, make_user)
    await upload_file(editor, alpha, "mute.mp4", video(audio=None), key="video-key-0002")
    await upload_file(editor, alpha, "quiet.mp4", video(audio="silence"), key="video-key-0003")
    await run_jobs(video_app)
    mute = await _asset(editor, alpha, "mute.mp4")
    quiet = await _asset(editor, alpha, "quiet.mp4")
    assert (mute["status"], mute["video"]["transcript_status"]) == ("ready", "none")
    assert (quiet["status"], quiet["video"]["transcript_status"]) == ("ready", "silent")
    for item in (mute, quiet):
        segments = (await editor.get(f"orgs/{alpha}/assets/{item['id']}/segments")).json()
        assert {segment["kind"] for segment in segments} == {"scene"}
    assert provider.transcriptions.call_count == 0


async def test_video_parts_follow_access_rules(
    video_app: FastAPI, clients: ClientFactory, make_user: MakeUser, provider: Provider
) -> None:
    """Another organization cannot read the scenes, keyframes or preview of a video."""
    root, editor, alpha = await _alpha(clients, make_user)
    await upload_file(editor, alpha, "clip.mp4", video(seconds=3), key="video-key-0004")
    await run_jobs(video_app)
    detail = await _asset(editor, alpha, "clip.mp4")
    segments = (await editor.get(f"orgs/{alpha}/assets/{detail['id']}/segments")).json()
    beta = await create_org(root, "beta")
    await make_user("mallory@example.com")
    mallory = clients()
    await sign_in(mallory, "mallory@example.com")
    await invite_and_join(root, mallory, beta, "mallory@example.com", "admin")
    base = f"orgs/{beta}/assets/{detail['id']}"
    for path in (
        f"{base}/segments",
        f"{base}/segments/{segments[0]['id']}/keyframe",
        f"{base}/proxy",
    ):
        assert (await mallory.get(path)).status_code == 404, path
    foreign = f"orgs/{alpha}/assets/{detail['id']}/proxy"
    assert (await mallory.get(foreign)).status_code in (403, 404)

    created = await editor.post(
        f"orgs/{alpha}/shares",
        json={
            "target_type": "asset",
            "target_id": detail["id"],
            "expires_in_days": 7,
            "password": "harbour-lights",
        },
    )
    assert created.status_code == 201, created.text
    visitor = clients()
    token = str(created.json()["url"]).split("/s#", 1)[1]
    opened = await visitor.post(
        "public/shares/session", json={"token": token, "password": "harbour-lights"}
    )
    assert opened.status_code == 200, opened.text
    shared = (await visitor.get("public/shares/current/assets")).json()["items"]
    assert shared[0]["duration_ms"] == detail["duration_ms"]
    played = await visitor.get(_path(shared[0]["proxy_url"]), headers={"Range": "bytes=0-9"})
    assert (played.status_code, len(played.content)) == (206, 10)
    assert played.headers["cache-control"] == "private, no-store"
    assert played.headers["referrer-policy"] == "no-referrer"


async def test_cancelled_index_job_stops_its_decoder(
    video_app: FastAPI,
    clients: ClientFactory,
    make_user: MakeUser,
    provider: Provider,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Cancelling a running video job kills the decoder and removes its temporary files."""
    marker = tmp_path / "decoder.pid"

    async def slow_probe(_: VideoProcessor, path: Path) -> VideoProbe:
        """Stand in for a long decoder run."""
        await run_confined((sys.executable, "-c", SLEEPER, str(marker)), b"", 60)
        raise AssertionError(f"the probe of {path} was not cancelled")

    monkeypatch.setattr(VideoProcessor, "probe", slow_probe)
    root, editor, alpha = await _alpha(clients, make_user)
    await upload_file(editor, alpha, "long.mp4", video(seconds=2), key="video-key-0005")
    services = _services(video_app)
    handlers = build_handlers(
        HandlerContext(
            services.session_factory,
            services.config,
            services.managed,
            services.upload_stores,
            services.sources,
            services.jobs,
            services.audit,
            services.ai,
            services.connectors,
            services.quotas,
            services.http,
        )
    )
    runner = JobRunner(services.session_factory, services.jobs, handlers, watch_seconds=0.2)
    await runner.run(await _take_one(services))
    job_id = await _take_one(services)
    running = asyncio.create_task(runner.run(job_id))
    pid = None
    for _ in range(100):
        pid = await asyncio.to_thread(_pid, marker)
        if pid is not None:
            break
        await asyncio.sleep(0.1)
    assert pid is not None
    work = Path(services.config.media.temp_dir or "")
    assert await asyncio.to_thread(_entries, work)
    cancelled = await root.post(f"orgs/{alpha}/jobs/{job_id}/cancel")
    assert cancelled.status_code == 200, cancelled.text
    assert cancelled.json()["state"] == "cancelled"
    await asyncio.wait_for(running, 10)
    with pytest.raises(ProcessLookupError):
        os.kill(pid, 0)
    assert await asyncio.to_thread(_entries, work) == []
    detail = await _asset(editor, alpha, "long.mp4")
    assert (detail["status"], detail["error_code"]) == ("failed", "cancelled")
    again = await root.post(f"orgs/{alpha}/jobs/{job_id}/cancel")
    assert (again.status_code, again.json()["code"]) == (409, "job_not_active")


async def _search(client: AsyncClient, org_id: str, query: str) -> list[dict[str, Any]]:
    """Return the hits of a search."""
    response = await client.post(f"orgs/{org_id}/search", json={"query": query})
    assert response.status_code == 200, response.text
    return cast("list[dict[str, Any]]", response.json()["hits"])


async def test_search_finds_video_moments_under_access_rules(
    video_app: FastAPI, clients: ClientFactory, make_user: MakeUser, provider: Provider
) -> None:
    """Search returns the matching scene and speech moments only to members who may see them."""
    root, editor, alpha = await _alpha(clients, make_user)
    await upload_file(editor, alpha, "talk.mp4", video(seconds=8, cut_at=3), key="video-key-0006")
    await run_jobs(video_app)

    spoken = await _search(editor, alpha, "lighthouse")
    assert [hit["asset"]["name"] for hit in spoken] == ["talk.mp4"]
    assert {"speech", "semantic"} <= set(spoken[0]["matched_fields"])
    first = spoken[0]["segments"][0]
    assert (first["kind"], first["start_ms"], first["end_ms"]) == ("speech", 500, 4000)
    assert first["text"].startswith("Hello from the lighthouse.")
    assert first["keyframe_url"] is None
    assert len(spoken[0]["segments"]) <= 3
    seen = await _search(editor, alpha, "test card")
    assert "scene" in seen[0]["matched_fields"]
    scene = next(item for item in seen[0]["segments"] if item["kind"] == "scene")
    assert scene["keyframe_url"].endswith(f"/segments/{scene['id']}/keyframe")

    collection = await editor.post(f"orgs/{alpha}/collections", json={"name": "Secret"})
    secret = collection.json()["id"]
    asset_id = spoken[0]["asset_id"]
    assert (await editor.put(f"orgs/{alpha}/collections/{secret}/assets/{asset_id}")).is_success
    restricted = await root.put(
        f"orgs/{alpha}/collections/{secret}/access", json={"restricted": True, "group_ids": []}
    )
    assert restricted.status_code == 200, restricted.text
    assert await _search(editor, alpha, "lighthouse") == []
    assert [hit["asset_id"] for hit in await _search(root, alpha, "lighthouse")] == [asset_id]
    beta = await create_org(root, "beta")
    assert await _search(root, beta, "lighthouse") == []
    assert (
        await editor.post(f"orgs/{beta}/search", json={"query": "lighthouse"})
    ).status_code == 404
