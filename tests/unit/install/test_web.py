import argparse
import asyncio
import socket
import time
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import httpx
import pytest

from framevory.install.files import InstallDir
from framevory_api.install import web
from install_support import BASE, ScriptedConsole

TOKEN = "t" * 43


@pytest.fixture
def folder(tmp_path: Path) -> InstallDir:
    """Return an empty installation folder."""
    return InstallDir(tmp_path / "install")


@pytest.fixture
def setup(folder: InstallDir) -> web.WebSetup:
    """Return a setup server state with a known token."""
    return web.WebSetup(folder=folder, token=TOKEN, expires_at=time.monotonic() + 600)


@pytest.fixture
async def client(setup: web.WebSetup) -> AsyncIterator[httpx.AsyncClient]:
    """Return a client of the setup app."""
    app = web.create_app(setup, ScriptedConsole([]))
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1:8099") as http:
        yield http


AUTH = {"Authorization": f"Bearer {TOKEN}"}


async def test_page_has_strict_headers(client: httpx.AsyncClient) -> None:
    """The page and its files carry strict security headers."""
    page = await client.get("/", params={"name": "../web.py"})
    script = await client.get("/app.js")

    assert page.status_code == 200
    assert "<title>Framevory setup</title>" in page.text
    assert "script-src 'self'" in page.headers["content-security-policy"]
    assert "frame-ancestors 'none'" in page.headers["content-security-policy"]
    assert page.headers["cache-control"] == "no-store"
    assert page.headers["referrer-policy"] == "no-referrer"
    assert script.headers["content-type"].startswith("text/javascript")
    assert (await client.get("/docs")).status_code == 404
    assert (await client.get("/openapi.json")).status_code == 404


async def test_defaults_need_the_token(client: httpx.AsyncClient, setup: web.WebSetup) -> None:
    """The API needs the token and counts wrong ones."""
    missing = await client.get("/api/defaults")
    wrong = await client.get("/api/defaults", headers={"Authorization": "Bearer nope"})
    right = await client.get("/api/defaults", headers=AUTH)

    assert missing.status_code == wrong.status_code == 401
    assert wrong.json() == {"error": "invalid_token"}
    assert "no-store" in wrong.headers["cache-control"]
    assert setup.wrong_tokens == 2
    assert right.status_code == 200
    body = right.json()
    assert body["defaults"] == {}
    assert {provider["name"] for provider in body["providers"]} >= {"openai", "ollama"}
    assert 0 < body["expires_in"] <= 600


async def test_too_many_wrong_tokens_stop_the_server(
    client: httpx.AsyncClient, setup: web.WebSetup
) -> None:
    """Ten wrong tokens end the setup."""
    for _ in range(web.MAX_WRONG_TOKENS):
        await client.post("/api/apply", json={"answers": BASE})

    assert setup.exit_code == web.EXIT_TOO_MANY_TOKENS
    response = await client.get("/api/defaults", headers=AUTH)
    assert response.status_code == 410
    assert response.json() == {"error": "setup_finished"}


async def test_expired_token(client: httpx.AsyncClient, setup: web.WebSetup) -> None:
    """An expired token ends the setup."""
    setup.expires_at = time.monotonic() - 1

    response = await client.get("/api/defaults", headers=AUTH)

    assert response.status_code == 410
    assert response.json() == {"error": "token_expired"}
    assert setup.exit_code == web.EXIT_EXPIRED


async def test_token_is_checked_before_the_body(
    client: httpx.AsyncClient, setup: web.WebSetup
) -> None:
    """The token is checked first and invalid bodies are not echoed."""
    unauthorized = await client.post("/api/check", content=b"not json")
    invalid = await client.post("/api/check", content=b'{"answers": "sk-secret"}', headers=AUTH)

    assert unauthorized.status_code == 401
    assert invalid.status_code == 422
    assert invalid.json() == {"error": "invalid_request"}
    assert "sk-secret" not in invalid.text


async def test_check_reports_errors_without_values(client: httpx.AsyncClient) -> None:
    """Validation errors name fields and never values."""
    answers: dict[str, Any] = {
        **BASE,
        "worker_concurrency": 99,
        "ai": {"provider": "openai", "api_key": "sk-secret", "models": {"vision": "m"}},
    }

    response = await client.post(
        "/api/check", json={"answers": answers, "test": True}, headers=AUTH
    )

    body = response.json()
    assert body["valid"] is False
    assert any(error.startswith("worker_concurrency") for error in body["errors"])
    assert "sk-secret" not in response.text


async def test_check_renders_and_tests(
    client: httpx.AsyncClient, folder: InstallDir, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A check renders and tests without writing files."""
    tested: list[str] = []

    async def fake_checks(answers: Any, target: InstallDir) -> list[Any]:
        """Remember the tested answers."""
        tested.append(str(answers.public_url))
        return []

    monkeypatch.setattr(web, "check_connections", fake_checks)

    response = await client.post("/api/check", json={"answers": BASE, "test": True}, headers=AUTH)

    assert response.json() == {"valid": True, "errors": [], "results": [], "notes": []}
    assert tested == ["https://photos.example.com/"]
    assert not folder.root.exists()


async def test_apply_writes_once(
    client: httpx.AsyncClient, setup: web.WebSetup, folder: InstallDir
) -> None:
    """Only one apply writes; the web mode never stores an admin."""
    admin = {"email": "a@example.com", "name": "A", "organization": "B"}
    first, second = await asyncio.gather(
        client.post("/api/apply", json={"answers": {**BASE, "admin": admin}}, headers=AUTH),
        client.post("/api/apply", json={"answers": BASE}, headers=AUTH),
    )

    statuses = sorted([first.status_code, second.status_code])
    assert statuses == [200, 410]
    assert setup.exit_code == 0
    assert folder.config_path.is_file()
    assert not (folder.state_dir / "admin.json").exists()
    assert (await client.get("/api/defaults", headers=AUTH)).status_code == 410


async def test_invalid_apply_keeps_the_server_running(
    client: httpx.AsyncClient, setup: web.WebSetup, folder: InstallDir
) -> None:
    """An invalid apply reports errors and allows another try."""
    answers = {**BASE, "backup": {"enabled": True}}

    response = await client.post("/api/apply", json={"answers": answers}, headers=AUTH)

    assert response.json() == {
        "applied": False,
        "errors": ["backup.repository is required when backups are enabled"],
    }
    assert setup.exit_code is None
    assert not folder.config_path.exists()


def test_lock_stops_a_second_server(folder: InstallDir) -> None:
    """A second lock fails while the first is held."""
    with web.setup_lock(folder), pytest.raises(web.SetupBusyError), web.setup_lock(folder):
        pass
    with web.setup_lock(folder):
        pass


def test_run_web_refuses_while_locked(folder: InstallDir) -> None:
    """The web mode stops when another setup server runs."""
    args = argparse.Namespace(
        dir=str(folder.root),
        skip_checks=False,
        token_minutes=30,
        url="http://127.0.0.1:8099",
        host="127.0.0.1",
        port=0,
    )
    console = ScriptedConsole([])

    with web.setup_lock(folder):
        assert web.run_web(args, console) == web.EXIT_BUSY

    assert console.output == ["error: another setup server is running"]


def free_port() -> int:
    """Return a port that is free now."""
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port: int = probe.getsockname()[1]
        return port


async def test_server_stops_when_the_token_expires(folder: InstallDir) -> None:
    """The server stops with exit code 5 at expiry."""
    setup = web.WebSetup(folder=folder, token=TOKEN, expires_at=time.monotonic() + 0.5)
    app = web.create_app(setup, ScriptedConsole([]))

    code = await asyncio.wait_for(web.serve(setup, app, "127.0.0.1", free_port()), 10)

    assert code == web.EXIT_EXPIRED


async def test_server_stops_after_apply(folder: InstallDir) -> None:
    """The server answers the apply and then stops."""
    setup = web.WebSetup(folder=folder, token=TOKEN, expires_at=time.monotonic() + 60)
    app = web.create_app(setup, ScriptedConsole([]))
    port = free_port()
    server = asyncio.create_task(web.serve(setup, app, "127.0.0.1", port))
    async with httpx.AsyncClient(base_url=f"http://127.0.0.1:{port}") as http:
        for _ in range(50):
            try:
                response = await http.post("/api/apply", json={"answers": BASE}, headers=AUTH)
                break
            except httpx.ConnectError:
                await asyncio.sleep(0.1)

    assert response.json()["applied"] is True
    assert await asyncio.wait_for(server, 10) == 0
