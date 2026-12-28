import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, cast

import httpx
import pytest
import pytest_asyncio
import respx
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from redis.asyncio import Redis
from sqlalchemy import select, update

from framevory import __version__
from framevory.auth.models import User
from framevory.common.clock import utcnow
from framevory.config.schema import FramevoryConfig, UpdatesConfig
from framevory.config.secrets import SecretResolver
from framevory.db.context import set_worker_context
from framevory.updates.agent import UpdateAgent
from framevory.updates.host import HostFolder
from framevory.updates.models import LatestRelease, UpdateRun
from framevory.updates.settings import UpdateSettingsLoader
from framevory_api.app import create_app
from framevory_api.services import Services
from integration.support import DEFAULT_PASSWORD, MakeUser, run_jobs, sign_in

RELEASES = "https://api.github.com/repos/framevory/framevory/releases"
NEW, NEWER = "8.1.0", "8.2.0"
SETTINGS = {"check": True, "automatic": False, "hour": 3, "time_zone": "Europe/Madrid"}
# 03:30 in Madrid; the date must be later than the real clock, which the services use.
AT_THREE = datetime(2100, 1, 15, 2, 30, tzinfo=UTC)


def feed(*versions: str) -> list[dict[str, Any]]:
    """Return releases as GitHub lists them."""
    return [
        {
            "tag_name": f"v{version}",
            "body": "### Added\n\n- **Faster** search. More words.\n",
            "html_url": f"https://github.com/framevory/framevory/releases/tag/v{version}",
            "published_at": "2026-12-26T10:00:00Z",
            "assets": [{"name": f"framevory-{version}.tar.gz"}],
        }
        for version in versions
    ]


@dataclass
class Server:
    """An instance with the update service, a scheduler and a clock that a test moves."""

    app: FastAPI
    folder: Path
    now: datetime
    agent: UpdateAgent

    @property
    def services(self) -> Services:
        """Return the services of the application."""
        return cast("Services", self.app.state.services)

    @property
    def request(self) -> Path:
        """Return the file that asks the server for an update."""
        return self.folder / "in" / "request"

    def take_request(self) -> list[str]:
        """Remove the request, as the server does, and return its parts."""
        parts = self.request.read_text(encoding="ascii").split()
        self.request.unlink()
        return parts

    async def report(self, run_id: str, state: str, step: str, **changes: str) -> None:
        """Write a status, as the server does, and let the scheduler read it."""
        moment = self.now.isoformat()
        status = {
            "id": run_id,
            "trigger": "button",
            "from": __version__,
            "to": NEW,
            "state": state,
            "step": step,
            "started_at": moment,
            "updated_at": moment,
            **changes,
        }
        (self.folder / "out" / "status.json").write_text(json.dumps(status), encoding="utf-8")
        await self.agent.tick()


async def _serve(
    config: FramevoryConfig, secrets: SecretResolver, folder: Path
) -> AsyncIterator[Server]:
    """Run the API with an update agent that uses a temporary folder."""
    app = create_app(config, secrets)
    async with app.router.lifespan_context(app):
        services = cast("Services", app.state.services)
        server: Server
        agent = UpdateAgent(
            services.session_factory,
            services.jobs,
            services.audit,
            HostFolder(folder),
            UpdateSettingsLoader(config.updates),
            clock=lambda: server.now,
        )
        server = Server(app, folder, utcnow(), agent)
        yield server


@pytest_asyncio.fixture
async def server(
    config: FramevoryConfig,
    secrets: SecretResolver,
    migrated: None,
    redis: Redis,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> AsyncIterator[Server]:
    """Run an instance that has the update service."""
    monkeypatch.setenv("FRAMEVORY_UPDATE_BUTTON", "on")
    for name in ("in", "out"):
        (tmp_path / name).mkdir()
    async for item in _serve(config, secrets, tmp_path):
        yield item


@pytest_asyncio.fixture
async def admin(server: Server, make_user: MakeUser) -> AsyncIterator[AsyncClient]:
    """Sign in an instance admin."""
    await make_user("root@example.com", admin=True)
    async with _signed_in(server.app) as client:
        yield client


@asynccontextmanager
async def _signed_in(app: FastAPI) -> AsyncIterator[AsyncClient]:
    """Open a client with the session of the instance admin."""
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver/api/v1/") as client:
        assert (await sign_in(client, "root@example.com")).status_code == 200
        yield client


async def _check(server: Server, respx_mock: respx.MockRouter, *versions: str) -> None:
    """Let the scheduler queue the daily check and the worker run it."""
    respx_mock.get(RELEASES).respond(json=feed(*versions))
    await server.agent.tick()
    assert await run_jobs(server.app) == 1


async def _start(admin: AsyncClient, version: str = NEW, password: str = DEFAULT_PASSWORD) -> Any:
    """Confirm an update."""
    return await admin.post("admin/updates/start", json={"version": version, "password": password})


async def _state(admin: AsyncClient) -> dict[str, Any]:
    """Return the update page."""
    response = await admin.get("admin/updates")
    assert response.status_code == 200, response.text
    state: dict[str, Any] = response.json()
    return state


async def _automatic(server: Server, admin: AsyncClient) -> list[str]:
    """Turn automatic updates on and let the hour come; returns the request."""
    response = await admin.put("admin/updates/settings", json={**SETTINGS, "automatic": True})
    assert response.status_code == 200, response.text
    server.now = AT_THREE
    await server.agent.tick()
    return server.take_request()


async def test_button_updates_the_server(
    server: Server, admin: AsyncClient, respx_mock: respx.MockRouter
) -> None:
    """The check finds a version, an admin confirms it, and the page follows the server."""
    before = await _state(admin)
    assert (before["current_version"], before["available"]) == (__version__, None)
    assert (before["check"], before["automatic"], before["button"]) == (True, False, True)
    await _check(server, respx_mock, NEW)
    found = await _state(admin)
    assert found["available"] == {
        "version": NEW,
        "highlights": ["Faster search."],
        "page_url": f"https://github.com/framevory/framevory/releases/tag/v{NEW}",
        "published_at": "2026-12-26T10:00:00Z",
    }

    started = await _start(admin)
    assert started.status_code == 202, started.text
    run = started.json()["active"]
    assert (run["state"], run["trigger"], run["started_by"]) == ("requested", "button", "Root")
    assert (await _start(admin)).json()["code"] == "update_running"
    await server.agent.tick()
    assert server.take_request() == [NEW, "button", run["id"]]
    await server.agent.tick()
    assert not server.request.exists()

    await server.report(run["id"], "running", "images")
    assert (await _state(admin))["active"]["step"] == "images"
    await server.report(run["id"], "succeeded", "done")
    await server.agent.tick()
    after = await _state(admin)
    assert (after["active"], after["failure"]) == (None, None)
    assert [(item["state"], item["to_version"]) for item in after["history"]] == [
        ("succeeded", NEW)
    ]
    events = (await admin.get("admin/audit")).json()["items"]
    actions = [(item["action"], item["result"]) for item in events if "updates" in item["action"]]
    assert actions == [("updates.finish", "success"), ("updates.start", "success")]


async def test_start_needs_the_password_and_the_newest_version(
    server: Server, admin: AsyncClient, respx_mock: respx.MockRouter
) -> None:
    """A stolen session or an old page cannot start an update."""
    assert (await _start(admin)).json()["code"] == "update_version_changed"
    await _check(server, respx_mock, NEW)

    wrong = await _start(admin, password="wrong password")
    assert (wrong.status_code, wrong.json()["code"]) == (401, "invalid_credentials")
    other = await _start(admin, NEWER)
    assert (other.status_code, other.json()["code"]) == (409, "update_version_changed")
    for _ in range(server.services.config.security.login_failures_per_account):
        await _start(admin, password="wrong password")
    assert (await _start(admin)).status_code == 429

    await server.agent.tick()
    assert not server.request.exists()
    assert (await _state(admin))["history"] == []


async def test_admin_without_a_password_signs_in_again(
    server: Server, admin: AsyncClient, respx_mock: respx.MockRouter
) -> None:
    """An admin of an external sign-in needs a sign-in of the last ten minutes."""
    await _check(server, respx_mock, NEW)
    factory = server.services.session_factory
    async with factory() as db, db.begin():
        old = utcnow() - timedelta(minutes=11)
        await db.execute(update(User).values(password_hash=None, last_login_at=old))
    assert (await _state(admin))["needs_password"] is False
    refused = await _start(admin, password="")
    assert (refused.status_code, refused.json()["code"]) == (403, "sign_in_again")

    async with factory() as db, db.begin():
        await db.execute(update(User).values(last_login_at=utcnow()))
    assert (await _start(admin, password="")).status_code == 202


async def test_failed_automatic_update_stops_the_next_ones(
    server: Server, admin: AsyncClient, respx_mock: respx.MockRouter
) -> None:
    """Newer versions wait too, until an admin updates by hand."""
    await _check(server, respx_mock, NEW)
    version, trigger, run_id = await _automatic(server, admin)
    assert (version, trigger) == (NEW, "automatic")
    await server.report(run_id, "running", "start", trigger="automatic")
    await server.report(run_id, "failed", "start", trigger="automatic")
    failed = await _state(admin)
    assert failed["automatic"] is True
    assert (failed["failure"]["id"], failed["failure"]["step"]) == (run_id, "start")

    server.now += timedelta(days=1)
    await _check(server, respx_mock, NEW, NEWER)
    await server.agent.tick()
    assert not server.request.exists()
    await admin.put("admin/updates/settings", json=SETTINGS)
    await admin.put("admin/updates/settings", json={**SETTINGS, "automatic": True})
    await server.agent.tick()
    assert not server.request.exists()
    assert (await _state(admin))["failure"]["id"] == run_id

    manual = (await _start(admin, NEWER)).json()["active"]
    async with server.services.session_factory() as db, db.begin():
        await set_worker_context(db)
        later = server.now + timedelta(minutes=1)
        await db.execute(
            update(UpdateRun).where(UpdateRun.id == manual["id"]).values(created_at=later)
        )
    server.now += timedelta(minutes=2)
    await server.report(manual["id"], "succeeded", "done", to=NEWER)
    assert (await _state(admin))["failure"] is None


async def test_automatic_update_waits_for_the_hour(
    server: Server, admin: AsyncClient, respx_mock: respx.MockRouter
) -> None:
    """The hour counts in the time zone of the admin, and one request is enough."""
    await _check(server, respx_mock, NEW)
    await admin.put("admin/updates/settings", json={**SETTINGS, "automatic": True})
    for hours in (-1, 1):
        server.now = AT_THREE + timedelta(hours=hours)
        await server.agent.tick()
        assert not server.request.exists()
    server.now = AT_THREE
    await server.agent.tick()
    server.take_request()
    server.now += timedelta(seconds=30)
    await server.agent.tick()
    assert not server.request.exists()
    async with server.services.session_factory() as db, db.begin():
        await set_worker_context(db)
        assert len((await db.scalars(select(UpdateRun))).all()) == 1


async def test_silent_server_is_a_failure(
    server: Server, admin: AsyncClient, respx_mock: respx.MockRouter
) -> None:
    """An update that the server does not start stops the automatic ones and is reported."""
    await _check(server, respx_mock, NEW)
    _, _, run_id = await _automatic(server, admin)
    server.now += timedelta(minutes=3)
    await server.agent.tick()

    failure = (await _state(admin))["failure"]
    assert (failure["id"], failure["state"], failure["step"]) == (run_id, "failed", "request")
    assert not server.request.exists()


async def test_command_updates_are_in_the_history(server: Server, admin: AsyncClient) -> None:
    """An update by the command of the server shows without a request of the app."""
    run_id = "0193f2f0-6c1e-7a44-9d5e-1b2c3d4e5f60"
    await server.report(run_id, "succeeded", "done", trigger="command", **{"from": "0.0.1"})

    (run,) = (await _state(admin))["history"]
    assert (run["id"], run["trigger"], run["from_version"]) == (run_id, "command", "0.0.1")


async def test_check_can_be_off(
    server: Server, admin: AsyncClient, respx_mock: respx.MockRouter
) -> None:
    """Without the check the server sends no request and offers no version."""
    await _check(server, respx_mock, NEW)
    off = {**SETTINGS, "check": False}
    refused = await admin.put("admin/updates/settings", json={**off, "automatic": True})
    assert (refused.status_code, refused.json()["code"]) == (409, "check_needed")
    response = await admin.put("admin/updates/settings", json=off)
    assert (response.json()["check"], response.json()["available"]) == (False, None)
    assert (await _start(admin)).json()["code"] == "update_version_changed"

    calls = respx_mock.calls.call_count
    server.now += timedelta(days=2)
    await server.agent.tick()
    assert await run_jobs(server.app) == 0
    assert respx_mock.calls.call_count == calls


async def test_failed_check_keeps_the_known_version(
    server: Server, admin: AsyncClient, respx_mock: respx.MockRouter
) -> None:
    """The page tells that GitHub did not answer, and the server asks again after six hours."""
    await _check(server, respx_mock, NEW)
    respx_mock.get(RELEASES).mock(side_effect=httpx.ConnectError("offline"))
    server.now += timedelta(days=1, minutes=1)
    await server.agent.tick()
    assert await run_jobs(server.app) == 1

    state = await _state(admin)
    assert (state["check_failed"], state["available"]["version"]) == (True, NEW)
    async with server.services.session_factory() as db, db.begin():
        await set_worker_context(db)
        await db.execute(update(LatestRelease).values(checked_at=server.now))
    respx_mock.get(RELEASES).respond(json=feed(NEWER))
    for hours, checks in ((5, 0), (2, 1)):
        server.now += timedelta(hours=hours)
        await server.agent.tick()
        assert await run_jobs(server.app) == checks
    assert (await _state(admin))["available"]["version"] == NEWER


@pytest.mark.parametrize(
    ("changes", "status"),
    [({"hour": 24}, 422), ({"time_zone": "Mars/Base"}, 422), ({"time_zone": "../etc"}, 422)],
)
async def test_settings_are_checked(
    admin: AsyncClient, changes: dict[str, Any], status: int
) -> None:
    """The hour and the time zone must exist."""
    response = await admin.put("admin/updates/settings", json={**SETTINGS, **changes})
    assert response.status_code == status


async def test_server_without_the_service(
    config: FramevoryConfig, secrets: SecretResolver, redis: Redis, make_user: MakeUser
) -> None:
    """The page shows the version, but nothing can start, and the file can lock the check."""
    await make_user("root@example.com", admin=True)
    locked = config.model_copy(update={"updates": UpdatesConfig(check=False)})
    app = create_app(locked, secrets)
    async with app.router.lifespan_context(app), _signed_in(app) as admin:
        state = await _state(admin)
        assert (state["button"], state["check"], state["check_locked"]) == (False, False, True)
        assert (await _start(admin)).json()["code"] == "update_button_off"
        on = await admin.put("admin/updates/settings", json=SETTINGS)
        assert on.json()["code"] == "check_locked"
        await admin.put("admin/updates/settings", json={**SETTINGS, "check": False})
    async with (
        (app := create_app(config, secrets)).router.lifespan_context(app),
        _signed_in(app) as admin,
    ):
        refused = await admin.put("admin/updates/settings", json={**SETTINGS, "automatic": True})
        assert refused.json()["code"] == "update_button_off"
