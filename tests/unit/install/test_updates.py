import json
import os
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path

import pytest

from release_support import SCRIPTS, archive, bash, installed, make_bundle, needs_bash, new_key

pytestmark = needs_bash

RUN_ID = "0193f2f0-6c1e-7a44-9d5e-1b2c3d4e5f60"
OLD, NEW = "1.2.3", "1.3.0"
# Commands that change the host write their arguments to $CALLS; $FAIL names calls that fail.
HOST = """
source "$1"
shift
require_root() { :; }
have_systemd() { [[ -z "${NO_SYSTEMD:-}" ]]; }
note() {
  printf '%s\\n' "$*" >>"$CALLS"
  [[ -z "${FAIL:-}" || ! "$*" =~ $FAIL ]]
}
systemctl() { note "systemctl $*"; }
docker() { note "docker $*"; }
curl() {
  note "curl ${*: -1}" || return 22
  cp "$BUNDLE" "$UPDATE_BUNDLE"
}
install() {
  local kept=()
  while [[ $# -gt 0 ]]; do
    case "$1" in -o | -g) shift ;; *) kept+=("$1") ;; esac
    shift
  done
  command install "${kept[@]}"
}
pull_images() { note "pull"; }
psql_owner() { [[ -f "$FRAMEVORY_DIR/migrated" ]] && echo 0002 || echo 0001; }
restore_database() { note "restore $(cat "$1")" && rm "$FRAMEVORY_DIR/migrated"; }
renew_update_button() { note "renew"; }
api_healthy() { note "health $(installed_version)"; }
sleep() { :; }
compose() {
  if [[ "$1" == up && -n "${MIGRATE:-}" && "$(installed_version)" == "$MIGRATE" ]]; then
    touch "$FRAMEVORY_DIR/migrated"
  fi
  note "$(installed_version) $*" || return 1
  if [[ "$*" == *pg_dump* ]]; then echo "the data"; fi
}
"""


@dataclass
class Host:
    """A folder with an installed release and stubs for the commands of the host."""

    root: Path
    folder: Path
    key: Path
    units: Path

    def run(self, command: str, *arguments: str, **env: str) -> subprocess.CompletedProcess[str]:
        """Run one function of the framevory script."""
        settings = {
            "FRAMEVORY_DIR": str(self.folder),
            "FRAMEVORY_SYSTEMD_DIR": str(self.units),
            "CALLS": str(self.root / "calls"),
            **env,
        }
        return bash(f'{HOST}\n{command} "$@"', str(SCRIPTS / "framevory"), *arguments, env=settings)

    @property
    def calls(self) -> list[str]:
        """Return what the script asked the host to do."""
        log = self.root / "calls"
        return log.read_text(encoding="utf-8").splitlines() if log.exists() else []

    @property
    def version(self) -> str:
        """Return the installed version."""
        text = (self.folder / "release" / "release.env").read_text(encoding="utf-8")
        return text.splitlines()[0].removeprefix("FRAMEVORY_VERSION=")

    @property
    def request(self) -> Path:
        """Return the file that the app writes to ask for an update."""
        return self.folder / "state" / "update" / "in" / "request"

    def status(self) -> dict[str, str]:
        """Return the status that the app reads."""
        text = (self.folder / "state" / "update" / "out" / "status.json").read_text("utf-8")
        status: dict[str, str] = json.loads(text)
        return status

    def progress(self) -> dict[str, str]:
        """Return the public progress."""
        text = (self.folder / "state" / "update" / "public" / "progress.json").read_text("utf-8")
        progress: dict[str, str] = json.loads(text)
        return progress

    def bundle(self, version: str, key: Path | None = None) -> str:
        """Pack a release of another version."""
        return str(archive(make_bundle(self.root / "new", key or self.key, version)))


@pytest.fixture
def host(tmp_path: Path, key: Path, bundle: Path) -> Host:
    """Return a host with version 1.2.3 and the update button."""
    folder = installed(tmp_path, bundle)
    units = tmp_path / "units"
    units.mkdir()
    host = Host(tmp_path, folder, key, units)
    with (folder / "release" / "release.env").open("a", encoding="utf-8") as stream:
        stream.write("FRAMEVORY_RELEASE_URL=https://example.com/releases/download\n")
    result = host.run("cmd_update_button", "on")
    assert result.returncode == 0, result.stderr
    (tmp_path / "calls").unlink()
    return host


def position(calls: list[str], part: str) -> int:
    """Return the place of the first call that contains a text."""
    return next(index for index, call in enumerate(calls) if part in call)


def test_nothing_writes_when_the_dump_is_made(host: Host) -> None:
    """The images arrive first, then the app stops, and only then the database is copied."""
    result = host.run("cmd_update", host.bundle(NEW))

    assert result.returncode == 0, result.stderr
    calls = host.calls
    order = [
        position(calls, part)
        for part in (
            "pull",
            f"{OLD} stop api worker scheduler",
            f"{OLD} exec -T postgres pg_dump",
            f"{NEW} up -d --wait",
            f"health {NEW}",
            "renew",
        )
    ]
    assert order == sorted(order)
    assert host.version == NEW
    status = host.status()
    assert (status["trigger"], status["from"], status["to"]) == ("command", OLD, NEW)
    assert (status["state"], status["step"]) == ("succeeded", "done")
    assert host.progress() == {"state": "succeeded", "step": "done"}


@pytest.mark.parametrize(
    ("fail", "step"),
    [
        ("^pull$", "images"),
        ("pg_dump", "backup"),
        (f"^{NEW} up", "start"),
        (f"^health {NEW}", "start"),
    ],
)
def test_failed_update_keeps_the_old_version(host: Host, fail: str, step: str) -> None:
    """The old version runs after a failure at any step, and the status names the step."""
    result = host.run("cmd_update", host.bundle(NEW), FAIL=fail)

    assert result.returncode != 0
    assert host.version == OLD
    assert (host.status()["state"], host.status()["step"]) == ("failed", step)
    assert not any(call.startswith("restore") for call in host.calls)
    if step != "images":
        assert f"Framevory {OLD} is running again" in result.stderr
        assert host.calls[-2:] == [f"{OLD} up -d --wait --remove-orphans", f"health {OLD}"]
    assert not list(host.folder.rglob("*.part"))


def test_failed_migration_restores_the_database(host: Host) -> None:
    """The dump comes back when the new version changed the database."""
    result = host.run("cmd_update", host.bundle(NEW), FAIL=f"^health {NEW}", MIGRATE=NEW)

    assert f"Framevory {OLD} is running again" in result.stderr
    assert "restore the data" in host.calls


def test_failed_return_is_reported(host: Host) -> None:
    """The status tells when the old version did not start either."""
    result = host.run("cmd_update", host.bundle(NEW), FAIL="^health")

    assert result.returncode != 0
    assert f"Framevory {OLD} did not start" in result.stderr
    assert (host.status()["state"], host.status()["step"]) == ("failed", "return")


def test_only_the_newest_dumps_stay(host: Host) -> None:
    """Each update adds a dump and removes the oldest ones."""
    folder = host.folder / "backup" / "pre-update"
    folder.mkdir(parents=True)
    for age in range(1, 5):
        dump = folder / f"db-1.0.{age}-x.dump"
        dump.write_text("old", encoding="utf-8")
        os.utime(dump, (time.time() - age * 3600,) * 2)

    host.run("cmd_update", host.bundle(NEW))

    names = sorted(path.name for path in folder.iterdir())
    assert names[:2] == ["db-1.0.1-x.dump", "db-1.0.2-x.dump"]
    assert len(names) == 3


def test_old_images_go_away_after_a_success(host: Host) -> None:
    """The images of the replaced version do not fill the disk."""
    release = host.folder / "release" / "release.env"
    release.write_text(
        release.read_text(encoding="utf-8").replace("example/backend", "example/old"),
        encoding="utf-8",
    )

    host.run("cmd_update", host.bundle(NEW))

    assert any(call.startswith("docker image rm example/old@") for call in host.calls)


def test_a_second_update_must_wait(host: Host) -> None:
    """Only one update or restore runs at a time."""
    result = host.run(
        'exec 9>"$FRAMEVORY_DIR/state/update.lock"; flock 9; cmd_update', host.bundle(NEW)
    )

    assert result.returncode != 0
    assert "another update or a restore is running" in result.stderr
    assert host.version == OLD


def test_version_is_downloaded_from_the_release_address(host: Host) -> None:
    """The command accepts a version and uses the address of the installed release."""
    result = host.run("cmd_update", NEW, BUNDLE=host.bundle(NEW))

    assert result.returncode == 0, result.stderr
    assert host.calls[0] == (
        f"curl https://example.com/releases/download/v{NEW}/framevory-{NEW}.tar.gz"
    )
    assert host.version == NEW


@pytest.mark.parametrize("trigger", ["button", "automatic"])
def test_request_starts_an_update(host: Host, trigger: str) -> None:
    """A request of the app runs the same update and keeps its id."""
    host.request.write_text(f"{NEW} {trigger} {RUN_ID}", encoding="utf-8")

    result = host.run("cmd_update_requested", BUNDLE=host.bundle(NEW))

    assert result.returncode == 0, result.stderr
    status = host.status()
    assert (status["id"], status["trigger"], status["state"]) == (RUN_ID, trigger, "succeeded")
    assert host.version == NEW
    assert not host.request.exists()


@pytest.mark.parametrize(
    "content",
    [
        "",
        NEW,
        f"{NEW} button",
        f"{NEW} command {RUN_ID}",
        f"{NEW} button {RUN_ID} --force",
        f"{NEW} button {RUN_ID}\n{NEW} button {RUN_ID}",
        f"../../{NEW} button {RUN_ID}",
        f"https://evil.example/{NEW} button {RUN_ID}",
        f"$(touch evil) button {RUN_ID}",
        f"{NEW}-{'a' * 5000} button {RUN_ID}",
        f"{' ' * 5000}{NEW} button {RUN_ID}",
    ],
)
def test_malformed_requests_do_nothing(host: Host, content: str) -> None:
    """Only a version, a start type and an id are accepted."""
    host.request.write_text(content, encoding="utf-8")

    result = host.run("cmd_update_requested", BUNDLE=host.bundle(NEW))

    assert result.returncode == 0
    assert "the update request is not valid" in result.stderr
    assert host.calls == []
    assert host.version == OLD
    assert not host.request.exists()


@pytest.mark.parametrize("kind", ["link", "broken-link", "pipe", "folder"])
def test_requests_that_are_not_files_do_nothing(host: Host, kind: str) -> None:
    """Links are not followed, and pipes do not block the service."""
    secret = host.root / "secret"
    secret.write_text(f"{NEW} button {RUN_ID}", encoding="utf-8")
    match kind:
        case "link":
            host.request.symlink_to(secret)
        case "broken-link":
            host.request.symlink_to(host.root / "missing")
        case "pipe":
            os.mkfifo(host.request)
        case _:
            (host.request / "deep").mkdir(parents=True)

    result = host.run("cmd_update_requested", BUNDLE=host.bundle(NEW))

    assert result.returncode == 0
    assert "the update request is not valid" in result.stderr
    assert host.calls == []
    assert not host.request.is_symlink()
    assert not host.request.exists()
    assert secret.read_text(encoding="utf-8").startswith(NEW)
    assert sorted(path.name for path in host.request.parent.parent.iterdir()) == [
        "in",
        "out",
        "public",
    ]


def test_old_request_does_nothing(host: Host) -> None:
    """A request that waited for more than ten minutes is ignored."""
    host.request.write_text(f"{NEW} button {RUN_ID}", encoding="utf-8")
    os.utime(host.request, (time.time() - 660,) * 2)

    result = host.run("cmd_update_requested", BUNDLE=host.bundle(NEW))

    assert "the update request is too old" in result.stderr
    assert host.calls == []


def test_request_cannot_install_an_older_version(host: Host) -> None:
    """A signed but older release is refused before anything changes."""
    host.request.write_text(f"1.2.0 button {RUN_ID}", encoding="utf-8")

    result = host.run("cmd_update_requested", BUNDLE=host.bundle("1.2.0"))

    assert "is older than the installed" in result.stderr
    assert (host.status()["state"], host.status()["step"]) == ("failed", "verify")
    assert len(host.calls) == 1


def test_request_needs_the_release_key(host: Host) -> None:
    """A download that another key signed is refused."""
    host.request.write_text(f"{NEW} automatic {RUN_ID}", encoding="utf-8")
    other = new_key(host.root / "other.pem")

    result = host.run("cmd_update_requested", BUNDLE=host.bundle(NEW, other))

    assert "signature is not valid" in result.stderr
    assert host.status()["step"] == "verify"
    assert host.version == OLD


def test_request_gets_the_version_that_it_names(host: Host) -> None:
    """A download with another version inside is refused."""
    host.request.write_text(f"{NEW} button {RUN_ID}", encoding="utf-8")

    result = host.run("cmd_update_requested", BUNDLE=host.bundle("1.4.0"))

    assert f"holds Framevory 1.4.0, not {NEW}" in result.stderr
    assert host.version == OLD


def test_failed_download_is_reported(host: Host) -> None:
    """The status tells that the release did not arrive."""
    host.request.write_text(f"{NEW} button {RUN_ID}", encoding="utf-8")

    result = host.run("cmd_update_requested", FAIL="^curl")

    assert result.returncode != 0
    assert (host.status()["state"], host.status()["step"]) == ("failed", "fetch")


def test_button_writes_units_and_mounts(host: Host) -> None:
    """The units watch the request file, and only the scheduler can write it."""
    path_unit = (host.units / "framevory-update.path").read_text(encoding="utf-8")
    service = (host.units / "framevory-update.service").read_text(encoding="utf-8")
    mounts = (host.folder / "compose.updates.yaml").read_text(encoding="utf-8")

    assert f"PathExists={host.request}" in path_unit
    assert "ExecStart=/usr/local/bin/framevory update-requested" in service
    assert mounts.count("/in") == 2
    assert "/run/framevory/update/out:ro" in mounts


def test_button_can_be_removed(host: Host) -> None:
    """Off removes the units, the mounts and the folder, and the installer remembers it."""
    result = host.run("cmd_update_button", "off")

    assert result.returncode == 0, result.stderr
    assert not any(host.units.iterdir())
    assert not (host.folder / "compose.updates.yaml").exists()
    assert not (host.folder / "state" / "update").exists()
    assert (host.folder / "state" / "update-button-off").exists()

    assert host.run("cmd_update_button", "on").returncode == 0
    assert not (host.folder / "state" / "update-button-off").exists()


def test_update_without_the_button_writes_no_status(host: Host) -> None:
    """The command works on hosts that have no update button."""
    host.run("cmd_update_button", "off")

    result = host.run("cmd_update", host.bundle(NEW))

    assert result.returncode == 0, result.stderr
    assert host.version == NEW
    assert not (host.folder / "state" / "update").exists()


def test_button_needs_systemd_and_an_address(host: Host) -> None:
    """The button is refused where it cannot work."""
    without_systemd = host.run("cmd_update_button", "on", NO_SYSTEMD="1")
    release = host.folder / "release" / "release.env"
    lines = release.read_text(encoding="utf-8").splitlines()
    release.write_text("\n".join(lines[:-1]) + "\n", encoding="utf-8")
    without_address = host.run("cmd_update_button", "on")

    assert "needs systemd" in without_systemd.stderr
    assert "no download address" in without_address.stderr
    assert without_systemd.returncode == without_address.returncode == 1


@pytest.mark.parametrize(
    ("before", "expected"),
    [("true", "Update button: on"), ("touch state/update-button-off", "Update button: off")],
)
def test_installer_respects_the_choice(host: Host, before: str, expected: str) -> None:
    """The installer turns the button on, but not after an admin turned it off."""
    host.run("cmd_update_button", "off")
    (host.folder / "state" / "update-button-off").unlink()
    script = f"""
source "$1"
FRAMEVORY_DIR="$2"
{HOST.split("shift", 1)[1]}
cd "$2"
{before}
offer_update_button
"""

    result = bash(
        script,
        str(SCRIPTS / "install.sh"),
        str(host.folder),
        env={"FRAMEVORY_SYSTEMD_DIR": str(host.units), "CALLS": str(host.root / "calls")},
    )

    assert expected in result.stdout, result.stderr
    assert (host.units / "framevory-update.path").exists() == (expected == "Update button: on")
