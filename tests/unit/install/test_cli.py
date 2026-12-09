import argparse
import json
from pathlib import Path
from typing import Any

import pytest
import yaml

from framevory.install.answers import InstallAnswers
from framevory.install.checks import CheckResult
from framevory.install.files import InstallDir
from framevory_api.install import cli
from install_support import BASE, OPENAI_AI, ScriptedConsole


def write_answers(path: Path, **changes: Any) -> Path:
    """Write an answers file."""
    path.write_text(yaml.safe_dump({**BASE, **changes}), encoding="utf-8")
    return path


def test_unattended_writes_the_installation(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Unattended mode writes the files and shows no secret values."""
    answers = write_answers(tmp_path / "answers.yaml", ai=OPENAI_AI)
    target = tmp_path / "install"

    code = cli.main(
        ["unattended", "--dir", str(target), "--answers", str(answers), "--skip-checks"]
    )

    assert code == 0
    folder = InstallDir(target)
    assert folder.config_path.is_file()
    assert folder.read_secret("ai_default") == "sk-test-key"
    output = capsys.readouterr().out
    assert "sk-test-key" not in output
    assert "db_owner_password" in output


def test_invalid_answers_write_nothing(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """Invalid answers stop with exit code 2 and write nothing."""
    answers = write_answers(tmp_path / "answers.yaml", worker_concurrency=0, ai=OPENAI_AI)
    target = tmp_path / "install"

    code = cli.main(["unattended", "--dir", str(target), "--answers", str(answers)])

    assert code == cli.EXIT_INVALID
    assert not target.exists()
    output = capsys.readouterr().out
    assert "worker_concurrency" in output
    assert "sk-test-key" not in output


def test_unreadable_answers(tmp_path: Path) -> None:
    """Broken or missing answers files stop with exit code 2."""
    broken = tmp_path / "answers.yaml"
    broken.write_text("instance_name: [", encoding="utf-8")
    arguments = ["validate", "--dir", str(tmp_path), "--answers"]

    assert cli.main([*arguments, str(broken)]) == cli.EXIT_INVALID
    assert cli.main([*arguments, str(tmp_path / "missing.yaml")]) == cli.EXIT_INVALID


def test_validate_writes_nothing(tmp_path: Path) -> None:
    """Validate mode checks the answers only."""
    answers = write_answers(tmp_path / "answers.yaml")
    target = tmp_path / "install"

    code = cli.main(["validate", "--dir", str(target), "--answers", str(answers), "--skip-checks"])

    assert code == 0
    assert not target.exists()


def test_failed_checks_stop_unattended(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Failed connection tests stop unattended mode with exit code 3."""

    async def failing(answers: InstallAnswers, folder: InstallDir) -> list[CheckResult]:
        """Report one failed test."""
        return [CheckResult("ai.vision", False, 12, "ai_auth_failed")]

    monkeypatch.setattr(cli, "check_connections", failing)
    answers = write_answers(tmp_path / "answers.yaml", ai=OPENAI_AI)
    target = tmp_path / "install"

    code = cli.main(["unattended", "--dir", str(target), "--answers", str(answers)])

    assert code == cli.EXIT_CHECKS_FAILED
    assert not target.exists()


def test_admin_details_are_kept_for_the_next_step(tmp_path: Path) -> None:
    """Admin details and the password file path are kept; never a password."""
    admin = {
        "email": "admin@example.com",
        "name": "Ada",
        "organization": "Demo Studio",
        "password_file": "/root/admin-password",
    }
    answers = write_answers(tmp_path / "answers.yaml", admin=admin)
    target = tmp_path / "install"
    arguments = ["unattended", "--dir", str(target), "--answers", str(answers), "--skip-checks"]

    assert cli.main(arguments) == 0

    state = InstallDir(target).state_dir
    assert json.loads((state / cli.ADMIN_FILE).read_text(encoding="utf-8")) == {
        "email": "admin@example.com",
        "name": "Ada",
        "organization": "Demo Studio",
        "slug": "demo-studio",
    }
    password_file = state / cli.ADMIN_PASSWORD_FILE
    assert password_file.read_text(encoding="utf-8") == "/root/admin-password\n"

    assert cli.main([*arguments, "--setup-done"]) == 0

    assert not (state / cli.ADMIN_FILE).exists()
    assert not password_file.exists()


def terminal_args(target: Path) -> argparse.Namespace:
    """Return arguments of the terminal mode."""
    return cli.build_parser().parse_args(["terminal", "--dir", str(target), "--setup-done"])


FRESH_REPLIES = ["", "https://photos.example.com", "", "n", "", "", "n"]


def test_terminal_writes_after_confirmation(tmp_path: Path) -> None:
    """Terminal mode writes after the confirmation."""
    target = tmp_path / "install"
    console = ScriptedConsole([*FRESH_REPLIES, "n", "y"])

    assert cli.run_terminal(terminal_args(target), console) == 0

    assert console.replies == []
    assert InstallDir(target).config_path.is_file()
    assert any(line.startswith("Configuration written") for line in console.output)


def test_terminal_cancel_writes_nothing(tmp_path: Path) -> None:
    """Terminal mode writes nothing when cancelled."""
    target = tmp_path / "install"
    console = ScriptedConsole([*FRESH_REPLIES, "n", "n", "n"])

    assert cli.run_terminal(terminal_args(target), console) == cli.EXIT_CANCELLED

    assert not target.exists()
