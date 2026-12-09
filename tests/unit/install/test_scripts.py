import os
import shutil
import subprocess
import tarfile
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[3]
SCRIPTS = REPO / "deploy" / "install"
BASH = shutil.which("bash") or "bash"
OPENSSL = shutil.which("openssl") or "openssl"
SHA256SUM = shutil.which("sha256sum") or "sha256sum"
BUNDLE_FILES = ("install.sh", "framevory", "compose.yaml", "release.env", "release-key.pub")
DIGEST = "sha256:" + "0" * 64

pytestmark = pytest.mark.skipif(
    os.name == "nt" or not shutil.which("bash") or not shutil.which("openssl"),
    reason="needs bash and openssl on a POSIX system",
)


def bash(
    script: str, *arguments: str, env: dict[str, str] | None = None
) -> subprocess.CompletedProcess[str]:
    """Run a bash snippet with positional arguments."""
    return subprocess.run(
        [BASH, "-c", script, "bash", *arguments],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        env={**os.environ, **(env or {})},
        check=False,
    )


def new_key(path: Path) -> Path:
    """Create an Ed25519 private key."""
    subprocess.run([OPENSSL, "genpkey", "-algorithm", "ed25519", "-out", str(path)], check=True)
    return path


def sign(folder: Path, key: Path) -> None:
    """Write SHA256SUMS and its signature."""
    sums = subprocess.run(
        [SHA256SUM, *BUNDLE_FILES], cwd=folder, capture_output=True, text=True, check=True
    )
    (folder / "SHA256SUMS").write_text(sums.stdout, encoding="utf-8")
    command = [OPENSSL, "pkeyutl", "-sign", "-inkey", str(key), "-rawin"]
    subprocess.run(
        [*command, "-in", "SHA256SUMS", "-out", "SHA256SUMS.sig"], cwd=folder, check=True
    )


def make_bundle(root: Path, key: Path, version: str) -> Path:
    """Create a signed bundle folder for one version."""
    folder = root / f"framevory-{version}"
    folder.mkdir(parents=True)
    for name in ("install.sh", "framevory"):
        shutil.copy(SCRIPTS / name, folder / name)
    (folder / "compose.yaml").write_text("services: {}\n", encoding="utf-8")
    (folder / "release.env").write_text(
        f"FRAMEVORY_VERSION={version}\nFRAMEVORY_BACKEND_IMAGE=example/backend@{DIGEST}\n",
        encoding="utf-8",
    )
    subprocess.run(
        [OPENSSL, "pkey", "-in", str(key), "-pubout", "-out", str(folder / "release-key.pub")],
        check=True,
    )
    sign(folder, key)
    return folder


def archive(folder: Path) -> Path:
    """Pack a bundle folder as a tar.gz file."""
    target = folder.parent / f"{folder.name}.tar.gz"
    with tarfile.open(target, "w:gz") as stream:
        stream.add(folder, arcname=folder.name)
    return target


@pytest.fixture
def key(tmp_path: Path) -> Path:
    """Return a release signing key."""
    return new_key(tmp_path / "release.pem")


@pytest.fixture
def bundle(tmp_path: Path, key: Path) -> Path:
    """Return a signed bundle folder."""
    return make_bundle(tmp_path / "bundles", key, "1.2.3")


VERIFY = 'source "$1"; verify_bundle "$2" "$3" && echo verified'


def test_signed_bundle_is_accepted(bundle: Path) -> None:
    """A bundle with matching checksums and signature passes."""
    result = bash(VERIFY, str(SCRIPTS / "framevory"), str(bundle), str(bundle / "release-key.pub"))

    assert result.stdout.strip() == "verified", result.stderr


def test_changed_file_is_refused(bundle: Path) -> None:
    """A file changed after signing fails the checksum test."""
    (bundle / "compose.yaml").write_text("services: {evil: {}}\n", encoding="utf-8")

    result = bash(VERIFY, str(SCRIPTS / "framevory"), str(bundle), str(bundle / "release-key.pub"))

    assert result.returncode == 1
    assert "do not match their checksums" in result.stderr


def test_extra_file_is_refused(bundle: Path) -> None:
    """A file without a checksum is refused."""
    (bundle / "extra.sh").write_text("echo hi\n", encoding="utf-8")

    result = bash(VERIFY, str(SCRIPTS / "framevory"), str(bundle), str(bundle / "release-key.pub"))

    assert "files without checksums" in result.stderr


def test_other_key_is_refused(bundle: Path, tmp_path: Path) -> None:
    """A signature made with another key is refused."""
    other = make_bundle(tmp_path / "other", new_key(tmp_path / "other.pem"), "1.2.3")

    result = bash(VERIFY, str(SCRIPTS / "framevory"), str(other), str(bundle / "release-key.pub"))

    assert "signature is not valid" in result.stderr


@pytest.mark.parametrize(
    ("older", "newer", "expected"),
    [("1.2.3", "1.10.0", 0), ("1.10.0", "1.2.3", 1), ("1.2.3", "1.2.3", 1), ("0.9", "1.0.0", 0)],
)
def test_version_order(older: str, newer: str, expected: int) -> None:
    """Versions compare by their numbers."""
    result = bash('source "$1"; version_lt "$2" "$3"', str(SCRIPTS / "framevory"), older, newer)

    assert result.returncode == expected


def test_relative_paths_start_at_the_install_folder() -> None:
    """Paths from .env resolve like Compose resolves them."""
    script = 'source "$1"; host_path ./backup/repository; host_path /srv/backups'

    result = bash(script, str(SCRIPTS / "framevory"), env={"FRAMEVORY_DIR": "/opt/framevory"})

    assert result.stdout.splitlines() == ["/opt/framevory/backup/repository", "/srv/backups"]


def test_backup_plan_reads_known_values_only(tmp_path: Path) -> None:
    """Only the three plan values are read, and nothing is evaluated."""
    marker = tmp_path / "evaluated"
    script = """
source "$1"
extra="$2"
admin_cli() {
  printf '%s\\n' "BACKUP_ENABLED=1" "BACKUP_ON_CALENDAR='*-*-* 03:00:00'" \\
    "BACKUP_RETENTION_DAYS=30" "PATH=/nowhere" "$extra"
}
load_backup_plan
printf '%s|%s|%s\\n' "$BACKUP_ENABLED" "$BACKUP_ON_CALENDAR" "$BACKUP_RETENTION_DAYS"
"""
    hostile = bash(script, str(SCRIPTS / "framevory"), f"BACKUP_ENABLED=$(touch {marker})")
    clean = bash(script, str(SCRIPTS / "framevory"), "")

    assert hostile.returncode == 1
    assert "not valid" in hostile.stderr
    assert not marker.exists()
    assert clean.stdout.strip() == "1|*-*-* 03:00:00|30", clean.stderr


def test_backup_timer_follows_the_plan(tmp_path: Path) -> None:
    """The timer gets the calendar of the plan and goes away when backups are off."""
    install = tmp_path / "opt"
    (install / "secrets").mkdir(parents=True)
    (install / "secrets" / "backup_target").write_text("/repository", encoding="utf-8")
    (install / "secrets" / "backup_password").write_text("secret", encoding="utf-8")
    units = tmp_path / "units"
    units.mkdir()
    script = """
source "$1"
calls="$2/calls"
enabled="$3"
have_systemd() { return 0; }
systemctl() { echo "systemctl $*" >> "$calls"; }
admin_cli() { printf '%s\\n' "BACKUP_ENABLED=$enabled" "BACKUP_ON_CALENDAR='Mon *-*-* 02:30:00'"; }
install_timer
"""
    env = {"FRAMEVORY_DIR": str(install), "FRAMEVORY_SYSTEMD_DIR": str(units)}

    on = bash(script, str(SCRIPTS / "framevory"), str(tmp_path), "1", env=env)

    assert on.returncode == 0, on.stderr
    timer = (units / "framevory-backup.timer").read_text(encoding="utf-8")
    assert "OnCalendar=Mon *-*-* 02:30:00" in timer
    service = (units / "framevory-backup.service").read_text(encoding="utf-8")
    assert "ExecStart=/usr/local/bin/framevory backup run" in service
    assert "enable --now framevory-backup.timer" in (tmp_path / "calls").read_text(encoding="utf-8")

    off = bash(script, str(SCRIPTS / "framevory"), str(tmp_path), "0", env=env)

    assert off.returncode == 0, off.stderr
    assert not any(units.iterdir())


def installed(tmp_path: Path, bundle: Path) -> Path:
    """Create an installation folder that holds a release."""
    folder = tmp_path / "opt"
    shutil.copytree(bundle, folder / "release")
    shutil.copy(bundle / "release-key.pub", folder / "release-key.pub")
    (folder / ".env").write_text("", encoding="utf-8")
    return folder


UPDATE = 'source "$1"; require_root() { :; }; cmd_update "$2" "${@:3}"'


def test_update_refuses_the_same_or_an_older_version(
    tmp_path: Path, bundle: Path, key: Path
) -> None:
    """Updates move forward only; the same version needs --force."""
    folder = installed(tmp_path, bundle)
    env = {"FRAMEVORY_DIR": str(folder)}
    same = archive(bundle)
    older = archive(make_bundle(tmp_path / "old", key, "1.2.0"))

    assert (
        "installed already" in bash(UPDATE, str(SCRIPTS / "framevory"), str(same), env=env).stderr
    )
    assert "is older" in bash(UPDATE, str(SCRIPTS / "framevory"), str(older), env=env).stderr


def test_update_trusts_only_the_installed_key(tmp_path: Path, bundle: Path) -> None:
    """A bundle signed with its own new key is refused."""
    folder = installed(tmp_path, bundle)
    other = archive(make_bundle(tmp_path / "other", new_key(tmp_path / "other.pem"), "2.0.0"))

    result = bash(
        UPDATE, str(SCRIPTS / "framevory"), str(other), env={"FRAMEVORY_DIR": str(folder)}
    )

    assert "signature is not valid" in result.stderr


def test_installer_options(bundle: Path) -> None:
    """The installer prints its version and refuses unknown options."""
    version = bash('"$1" --version', str(bundle / "install.sh"))
    wrong = bash('"$1" --mode nope', str(bundle / "install.sh"))
    unattended = bash('"$1" --mode unattended', str(bundle / "install.sh"))

    assert version.stdout.strip() == "1.2.3"
    assert wrong.returncode == 2
    assert unattended.returncode == 2
    assert "needs --config" in unattended.stderr


def large_disk(tmp_path: Path) -> dict[str, str]:
    """Put a df stub on PATH that reports 200 GiB free."""
    stubs = tmp_path / "stubs"
    stubs.mkdir()
    df = stubs / "df"
    df.write_text(
        "#!/bin/sh\necho 'Filesystem 1024-blocks Used Available Capacity Mounted'\n"
        "echo 'disk 300000000 1 209715200 1% /'\n",
        encoding="utf-8",
    )
    df.chmod(0o755)
    return {"PATH": f"{stubs}:{os.environ['PATH']}"}


def enough_memory() -> bool:
    """Return whether this machine passes the memory check."""
    meminfo = Path("/proc/meminfo")
    if not meminfo.exists():
        return False
    lines = meminfo.read_text(encoding="utf-8").splitlines()
    total = next(line for line in lines if line.startswith("MemTotal"))
    return int(total.split()[1]) >= 3584 * 1024


needs_installable_host = pytest.mark.skipif(
    not enough_memory() or shutil.which("docker") is not None,
    reason="needs 4 GiB of memory and no Docker",
)


@needs_installable_host
def test_dry_run_changes_nothing(tmp_path: Path, bundle: Path) -> None:
    """A dry run checks the system and prints the planned commands only."""
    answers = tmp_path / "answers.yaml"
    answers.write_text("public_url: http://localhost\n", encoding="utf-8")
    target = tmp_path / "opt"

    result = bash(
        '"$1" --dry-run --allow-unsupported-os --mode unattended --config "$2" --dir "$3"',
        str(bundle / "install.sh"),
        str(answers),
        str(target),
        env=large_disk(tmp_path),
    )

    assert result.returncode == 0, result.stderr
    assert "Docker: not installed" in result.stdout
    assert "download.docker.com" in result.stdout
    assert "framevory-install unattended" in result.stdout
    assert not target.exists()


@needs_installable_host
def test_installer_refuses_another_release(tmp_path: Path, bundle: Path, key: Path) -> None:
    """A rerun with another version or key points to framevory update."""
    folder = installed(tmp_path, make_bundle(tmp_path / "old", key, "1.0.0"))
    command = '"$1" --dry-run --allow-unsupported-os --dir "$2"'
    env = large_disk(tmp_path)

    version = bash(command, str(bundle / "install.sh"), str(folder), env=env)
    (folder / "release-key.pub").write_text("other key\n", encoding="utf-8")
    other_key = bash(command, str(bundle / "install.sh"), str(folder), env=env)

    assert "use 'framevory update'" in version.stderr
    assert "another release key" in other_key.stderr


HEALTHY_HOST = """
source "$1"
shift
DRY_RUN=1
uname() { echo x86_64; }
nproc() { echo 8; }
memory_kib() { echo 16777216; }
kib_free() { echo 524288000; }
os_value() { case "$1" in ID) echo ubuntu ;; VERSION_ID) echo 24.04 ;; esac; }
"""


def installer(body: str, *arguments: str, env: dict[str, str] | None = None) -> str:
    """Source install.sh on a healthy host, run a body and return all output."""
    result = bash(HEALTHY_HOST + body, str(SCRIPTS / "install.sh"), *arguments, env=env)
    return f"{result.returncode}\n{result.stdout}{result.stderr}"


@pytest.mark.parametrize(
    ("stub", "expected"),
    [
        ("", "0\nSystem: ubuntu 24.04"),
        (
            'os_value() { [[ "$1" == ID ]] && echo fedora || echo 41; }',
            "fedora 41 is not supported",
        ),
        ("uname() { echo aarch64; }", "needs an x86_64 processor"),
        ("memory_kib() { echo 3145728; }", "needs at least 4 GiB of memory"),
        ("memory_kib() { echo 6291456; }", "warning: less than 8 GiB of memory"),
        ("nproc() { echo 2; }", "warning: fewer than 4 processor cores"),
        ("kib_free() { echo 10485760; }", "has 10 GiB free; Framevory needs at least 20 GiB"),
        ("kib_free() { echo 52428800; }", "warning: The installation folder has 50 GiB free"),
    ],
)
def test_system_checks(stub: str, expected: str) -> None:
    """The preflight refuses or warns about the host."""
    assert expected in installer(f"{stub}\npreflight_system")


def test_unsupported_system_needs_the_flag() -> None:
    """--allow-unsupported-os turns the refusal into a warning."""
    stub = 'os_value() { [[ "$1" == ID ]] && echo fedora || echo 41; }'

    output = installer(f"{stub}\nALLOW_UNSUPPORTED_OS=1\npreflight_system")

    assert output.startswith("0\n")
    assert "continuing because of --allow-unsupported-os" in output


DOCKER_STUB = """
stub_server="$1"
stub_plugin="$2"
docker() {
  case "$*" in
    "version --format {{.Server.Version}}") echo "$stub_server" ;;
    "compose version --short") [[ -n "$stub_plugin" ]] && echo "$stub_plugin" ;;
    "info --format {{.DockerRootDir}}") echo /var/lib/docker ;;
    *) echo '{"runc":{}}' ;;
  esac
}
preflight_docker
"""


@pytest.mark.parametrize(
    ("server", "plugin", "expected"),
    [
        ("27.3.1", "v2.29.7", "0\nDocker: 27.3.1, Compose: 2.29.7"),
        ("20.10.24", "v2.29.7", "Docker 20.10.24 is too old"),
        ("27.3.1", "", "the Docker Compose plugin is missing"),
        ("27.3.1", "v2.17.3", "Docker Compose 2.17.3 is too old"),
    ],
)
def test_docker_versions(server: str, plugin: str, expected: str) -> None:
    """Docker and Compose must be recent enough."""
    assert expected in installer(DOCKER_STUB, server, plugin)


def test_gpu_runtime_is_optional() -> None:
    """A host without the NVIDIA runtime passes with a note."""
    assert "NVIDIA runtime: absent (optional" in installer(DOCKER_STUB, "27.3.1", "v2.29.7")


PORTS = """
FRAMEVORY_DIR="$1"
running="$2"
ss() { echo "LISTEN 0 4096 0.0.0.0:80 0.0.0.0:*"; }
compose() { [[ -n "$running" ]] && echo caddy; return 0; }
check_ports
echo checked
"""


def test_busy_port_is_refused(tmp_path: Path) -> None:
    """A port that another program uses stops the start."""
    (tmp_path / ".env").write_text("FRAMEVORY_HTTP_BIND=0.0.0.0:80\n", encoding="utf-8")

    other = installer(PORTS, str(tmp_path), "")
    ours = installer(PORTS, str(tmp_path), "yes")

    assert "port 80 is in use by another program" in other
    assert ours.startswith("0\n")
    assert "checked" in ours


CONSENT = """
calls="$1"
MODE="$2"
INSTALL_DEPENDENCIES="$3"
ASSUME_YES="$4"
DRY_RUN=0
NEEDS_DOCKER=1
bash() { printf '%s\n' "$@" >"$calls"; }
start_docker() { :; }
preflight_docker() { NEEDS_DOCKER=0; }
install_dependencies
echo installed
"""


@pytest.mark.parametrize(
    ("mode", "allowed", "yes", "expected"),
    [
        ("unattended", "0", "0", "run again with --install-dependencies"),
        ("unattended", "0", "1", "run again with --install-dependencies"),
        ("terminal", "0", "0", "install the missing software, then run install.sh again"),
        ("terminal", "0", "1", "installed"),
        ("unattended", "1", "0", "installed"),
    ],
)
def test_dependencies_need_consent(
    tmp_path: Path, mode: str, allowed: str, yes: str, expected: str
) -> None:
    """Software is installed only after a yes or --install-dependencies."""
    calls = tmp_path / "calls"

    output = installer(CONSENT, str(calls), mode, allowed, yes)

    assert expected in output
    assert calls.exists() == (expected == "installed")
    if calls.exists():
        assert "docker-compose-plugin" in calls.read_text(encoding="utf-8")


def test_rerun_with_the_same_release_continues(tmp_path: Path, bundle: Path) -> None:
    """The same version and key let the installer run again."""
    folder = installed(tmp_path, bundle)
    script = 'source "$1"; FRAMEVORY_DIR="$2"; check_installed_release && echo continue'

    result = bash(script, str(bundle / "install.sh"), str(folder))

    assert result.stdout.strip() == "continue", result.stderr


STOPPED_DOCKER = """
started="$1/started"
DRY_RUN="$2"
stub_answers="$3"
sleep() { :; }
run_docker_service() { touch "$started"; }
docker() {
  case "$*" in
    "version --format {{.Server.Version}}")
      if [[ -f "$started" && "$stub_answers" == yes ]]; then echo 27.3.1; else return 1; fi ;;
    "compose version --short") echo v2.29.7 ;;
    "info --format {{.DockerRootDir}}") echo /var/lib/docker ;;
    *) echo '{}' ;;
  esac
}
preflight_docker
"""


@pytest.mark.parametrize(
    ("dry_run", "answers", "expected"),
    [
        ("0", "yes", "0\nDocker: 27.3.1, Compose: 2.29.7"),
        ("0", "no", "Docker started but does not answer"),
        ("1", "no", "0\nDocker: installed, not running"),
    ],
)
def test_stopped_docker_is_started(
    tmp_path: Path, dry_run: str, answers: str, expected: str
) -> None:
    """The installer starts Docker and waits until it answers; a dry run only reports it."""
    assert expected in installer(STOPPED_DOCKER, str(tmp_path), dry_run, answers)


def test_unreachable_registry_is_reported(bundle: Path) -> None:
    """A failed pull names the image and the registry access."""
    script = """
source "$1"
docker() { return 1; }
pull_images "$2"
"""
    release = bundle / "release.env"
    release.write_text(
        "".join(
            f"FRAMEVORY_{name}_IMAGE=example/{name.lower()}@{DIGEST}\n"
            for name in ("BACKEND", "WEB", "POSTGRES", "REDIS", "RUSTFS", "RESTIC")
        ),
        encoding="utf-8",
    )

    result = bash(script, str(SCRIPTS / "framevory"), str(release))

    assert result.returncode == 1
    assert f"cannot pull example/backend@{DIGEST}" in result.stderr
