import os
import shutil
import subprocess
import tarfile
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
SCRIPTS = REPO / "deploy" / "install"
BASH = shutil.which("bash") or "bash"
OPENSSL = shutil.which("openssl") or "openssl"
SHA256SUM = shutil.which("sha256sum") or "sha256sum"
BUNDLE_FILES = ("install.sh", "framevory", "compose.yaml", "release.env", "release-key.pub")
DIGEST = "sha256:" + "0" * 64

needs_bash = pytest.mark.skipif(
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


def installed(tmp_path: Path, bundle: Path) -> Path:
    """Create an installation folder that holds a release."""
    folder = tmp_path / "opt"
    shutil.copytree(bundle, folder / "release")
    shutil.copy(bundle / "release-key.pub", folder / "release-key.pub")
    (folder / ".env").write_text("", encoding="utf-8")
    return folder
