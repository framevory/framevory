import json
from pathlib import Path
from uuid import UUID

import pytest

from framevory.updates.host import HostFolder, button_available
from framevory.updates.models import UpdateRun, UpdateState, UpdateStep, UpdateTrigger

RUN_ID = "0193f2f0-6c1e-7a44-9d5e-1b2c3d4e5f60"
STATUS = {
    "id": RUN_ID,
    "trigger": "automatic",
    "from": "1.0.0",
    "to": "1.1.0",
    "state": "failed",
    "step": "start",
    "started_at": "2026-12-27T03:00:00Z",
    "updated_at": "2026-12-27T03:01:00Z",
}


def test_request_has_the_form_that_the_server_accepts(tmp_path: Path) -> None:
    """The file holds the version, the start type and the id, and appears in one step."""
    folder = HostFolder(tmp_path)
    assert not folder.available
    (tmp_path / "in").mkdir()

    folder.send(UpdateRun(id=UUID(RUN_ID), trigger=UpdateTrigger.BUTTON, to_version="1.1.0"))

    assert folder.available
    assert [path.name for path in (tmp_path / "in").iterdir()] == ["request"]
    assert (tmp_path / "in" / "request").read_text("ascii") == f"1.1.0 button {RUN_ID}"


def test_status_is_read(tmp_path: Path) -> None:
    """The status of the server names the update, its state and its step."""
    (tmp_path / "out").mkdir()
    (tmp_path / "out" / "status.json").write_text(json.dumps(STATUS), encoding="utf-8")

    status = HostFolder(tmp_path).status()

    assert status is not None
    assert (status.id, status.to_version) == (UUID(RUN_ID), "1.1.0")
    assert (status.state, status.step) == (UpdateState.FAILED, UpdateStep.START)


@pytest.mark.parametrize(
    "content",
    [
        "",
        "{",
        json.dumps({**STATUS, "state": "requested"}),
        json.dumps({**STATUS, "step": "other"}),
        json.dumps({**STATUS, "to": "9" * 5000}),
    ],
)
def test_unusable_status_is_ignored(tmp_path: Path, content: str) -> None:
    """A status in another form counts as no status."""
    (tmp_path / "out").mkdir()
    (tmp_path / "out" / "status.json").write_text(content, encoding="utf-8")

    assert HostFolder(tmp_path).status() is None
    assert HostFolder(tmp_path / "missing").status() is None


def test_button_needs_the_service() -> None:
    """The server tells the app that the service exists."""
    assert button_available({"FRAMEVORY_UPDATE_BUTTON": "on"})
    assert not button_available({})
