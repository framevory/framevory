import argparse
import asyncio
import shlex
import sys
from collections.abc import Sequence
from pathlib import Path

import yaml
from pydantic import ValidationError

from framevory.install.answers import MODEL_TASKS, InstallAnswers
from framevory.install.checks import CheckResult, check_connections
from framevory.install.defaults import current_defaults, stored_secrets
from framevory.install.files import InstallDir, write_atomic
from framevory.install.prompts import (
    CLOUD_LABELS,
    Console,
    Questions,
    TerminalConsole,
    errors_of,
)
from framevory.install.render import InstallError, Rendered, apply, render

EXIT_INVALID = 2
EXIT_CHECKS_FAILED = 3
EXIT_CANCELLED = 4
ADMIN_FILE = "admin.env"


def write_admin_state(answers: InstallAnswers, folder: InstallDir) -> None:
    """Keep the first admin details as shell assignments for install.sh; never the password."""
    folder.state_dir.mkdir(parents=True, exist_ok=True)
    path = folder.state_dir / ADMIN_FILE
    admin = answers.admin
    if admin is None:
        path.unlink(missing_ok=True)
        return
    values = {
        "ADMIN_EMAIL": admin.email,
        "ADMIN_NAME": admin.name,
        "ADMIN_ORGANIZATION": admin.organization,
        "ADMIN_SLUG": admin.slug,
        "ADMIN_PASSWORD_FILE": admin.password_file or "",
    }
    lines = "".join(f"{key}={shlex.quote(value)}\n" for key, value in values.items())
    write_atomic(path, lines, 0o600)


def commit(
    answers: InstallAnswers, rendered: Rendered, folder: InstallDir, console: Console
) -> None:
    """Write the files and report what changed, without secret values."""
    created = apply(rendered, folder)
    write_admin_state(answers, folder)
    for note in rendered.notes:
        console.say(f"Note: {note}")
    if created:
        console.say("New secrets: " + ", ".join(created))
    console.say(f"Configuration written to {folder.root}.")


def report(results: list[CheckResult], console: Console) -> bool:
    """Show connection test results; return whether all passed."""
    for result in results:
        outcome = "ok" if result.ok else f"failed ({result.error_code})"
        console.say(f"  {result.name}: {outcome}, {result.latency_ms} ms")
    return all(result.ok for result in results)


def summary(answers: InstallAnswers, console: Console) -> None:
    """Show the answers in a few lines, without secrets."""
    ai, storage = answers.ai, answers.storage
    tasks = ", ".join(task.value for task in MODEL_TASKS if ai.models.of(task))
    if ai.keep:
        ai_text = "current settings"
    else:
        ai_text = f"{ai.provider} ({tasks})" if ai.provider else "none"
    folders = ", ".join(folder.host_path for folder in answers.local_folders)
    drives = ", ".join(
        label for name, label in CLOUD_LABELS.items() if getattr(answers.connectors, name, None)
    )
    backup = answers.backup
    lines = [
        f"Name: {answers.instance_name}",
        f"Address: {answers.public_url} (Caddy site {answers.site_address})",
        f"Storage: {'bundled RustFS' if storage.type == 'bundled' else storage.endpoint}",
        f"Server folders: {folders or 'none'}",
        f"AI: {ai_text}",
        f"Cloud drives: {drives or 'none'}",
        f"Backups: {'on, ' + backup.schedule if backup.enabled else 'off'}",
    ]
    console.say("\nSummary")
    for line in lines:
        console.say(f"  {line}")


def _render(answers: InstallAnswers, folder: InstallDir, console: Console) -> Rendered | None:
    """Render answers, or report why they are not valid."""
    try:
        return render(answers, folder)
    except InstallError as exc:
        for line in str(exc).splitlines():
            console.say(f"  {line}")
        return None


def run_terminal(args: argparse.Namespace, console: Console) -> int:
    """Ask the questions in the terminal, test connections and write the files."""
    folder = InstallDir(Path(args.dir))
    questions = Questions(console, current_defaults(folder), stored_secrets(folder))
    while True:
        answers = questions.all(with_admin=not args.setup_done)
        rendered = _render(answers, folder, console)
        if rendered is not None:
            summary(answers, console)
            passed = True
            if not args.skip_checks and questions.yes(
                "Test the connections now? AI tasks get one small request each", True
            ):
                passed = report(asyncio.run(check_connections(answers, folder)), console)
            accepted = passed or questions.yes(
                "Some tests failed. Write the configuration anyway", False
            )
            if accepted and questions.yes("Write the configuration", True):
                commit(answers, rendered, folder, console)
                return 0
        if not questions.yes("Answer the questions again", True):
            return EXIT_CANCELLED


def load_answers(path: Path, console: Console) -> InstallAnswers | None:
    """Read and validate an answers file."""
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
        return InstallAnswers.model_validate(raw)
    except OSError as exc:
        console.say(f"error: cannot read {path}: {exc.strerror}")
    except yaml.YAMLError:
        console.say(f"error: {path} is not valid YAML")
    except ValidationError as exc:
        for line in errors_of(exc):
            console.say(f"error: {line}")
    return None


def run_unattended(args: argparse.Namespace, console: Console, *, write: bool = True) -> int:
    """Validate an answers file, test connections and write the files without questions."""
    folder = InstallDir(Path(args.dir))
    answers = load_answers(Path(args.answers), console)
    if answers is None:
        return EXIT_INVALID
    if args.setup_done:
        answers = answers.model_copy(update={"admin": None})
    rendered = _render(answers, folder, console)
    if rendered is None:
        return EXIT_INVALID
    if not args.skip_checks and not report(
        asyncio.run(check_connections(answers, folder)), console
    ):
        return EXIT_CHECKS_FAILED
    if write:
        commit(answers, rendered, folder, console)
    else:
        console.say("The answers are valid.")
    return 0


def build_parser() -> argparse.ArgumentParser:
    """Build the parser of framevory-install."""
    parser = argparse.ArgumentParser(prog="framevory-install", description=__doc__)
    modes = parser.add_subparsers(dest="mode", required=True)
    for name in ("terminal", "unattended", "validate", "web"):
        mode = modes.add_parser(name)
        mode.add_argument("--dir", default="/install", help="installation folder")
        mode.add_argument("--setup-done", action="store_true", help="skip the first admin")
        mode.add_argument("--skip-checks", action="store_true", help="do not test connections")
        if name in ("unattended", "validate"):
            mode.add_argument("--answers", required=True, help="answers file (YAML)")
        if name == "web":
            # The installer publishes the container port on 127.0.0.1 unless told otherwise.
            mode.add_argument("--host", default="0.0.0.0", help="address inside the container")  # noqa: S104
            mode.add_argument("--port", type=int, default=8099)
            mode.add_argument("--url", default="http://127.0.0.1:8099", help="address to open")
            mode.add_argument("--token-minutes", type=int, default=30)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Run framevory-install."""
    args = build_parser().parse_args(argv)
    console = TerminalConsole()
    try:
        if args.mode == "terminal":
            return run_terminal(args, console)
        if args.mode == "unattended":
            return run_unattended(args, console)
        if args.mode == "validate":
            return run_unattended(args, console, write=False)
        from framevory_api.install.web import run_web

        return run_web(args, console)
    except KeyboardInterrupt:
        console.say("\nCancelled.")
        return EXIT_CANCELLED


if __name__ == "__main__":
    sys.exit(main())
