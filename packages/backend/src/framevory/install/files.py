import os
import secrets
import tempfile
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import yaml

GENERATED_SECRETS = (
    "db_owner_password",
    "db_app_password",
    "redis_password",
    "instance_secret_key",
)
OPTIONAL_SECRETS = (
    "ai_default",
    "backup_target",
    "backup_password",
    "backup_s3_access_key",
    "backup_s3_secret_key",
)
SECRET_MODE = 0o644  # readable by the non-root container user; the 0700 folder blocks host users
SECRETS_DIR_MODE = 0o700


def random_secret(size: int = 32) -> str:
    """Return a random hex value with the given number of bytes."""
    return secrets.token_hex(size)


def write_atomic(path: Path, text: str, mode: int) -> None:
    """Replace a file in one step so that a reader never sees half a file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    handle, temporary = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    try:
        with os.fdopen(handle, "w", encoding="utf-8", newline="\n") as stream:
            stream.write(text)
        Path(temporary).chmod(mode)
        Path(temporary).replace(path)
    except BaseException:
        Path(temporary).unlink(missing_ok=True)
        raise


def parse_env(text: str) -> dict[str, str]:
    """Read KEY=VALUE lines of a Compose environment file."""
    values: dict[str, str] = {}
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue
        key, _, value = stripped.partition("=")
        values[key.strip()] = value.strip()
    return values


def format_env(values: Mapping[str, str]) -> str:
    """Write KEY=VALUE lines in key order."""
    return "".join(f"{key}={values[key]}\n" for key in sorted(values))


class InstallDir:
    """Files of one installation: configuration, Compose settings, secrets and state."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.config_path = root / "framevory.yaml"
        self.env_path = root / ".env"
        self.media_compose_path = root / "compose.media.yaml"
        self.secrets_dir = root / "secrets"
        self.state_dir = root / "state"

    def read_config(self) -> dict[str, Any] | None:
        """Return the raw configuration of an earlier install, if any."""
        if not self.config_path.is_file():
            return None
        raw = yaml.safe_load(self.config_path.read_text(encoding="utf-8"))
        return raw if isinstance(raw, dict) else None

    def read_env(self) -> dict[str, str]:
        """Return the Compose settings of an earlier install."""
        if not self.env_path.is_file():
            return {}
        return parse_env(self.env_path.read_text(encoding="utf-8"))

    def read_media_folders(self) -> dict[str, str]:
        """Return the host folder of each local media folder id."""
        if not self.media_compose_path.is_file():
            return {}
        raw = yaml.safe_load(self.media_compose_path.read_text(encoding="utf-8")) or {}
        folders: dict[str, str] = {}
        for volume in raw.get("services", {}).get("api", {}).get("volumes", []):
            if isinstance(volume, dict) and str(volume.get("target", "")).startswith("/media/"):
                folders[str(volume["target"]).removeprefix("/media/")] = str(volume["source"])
        return folders

    def has_secret(self, name: str) -> bool:
        """Return whether a secret file exists and is not empty."""
        path = self.secrets_dir / name
        return path.is_file() and path.stat().st_size > 0

    def read_secret(self, name: str) -> str | None:
        """Return a stored secret without its trailing newline."""
        if not self.has_secret(name):
            return None
        return (self.secrets_dir / name).read_text(encoding="utf-8").rstrip("\r\n")

    def prepare_secrets(self) -> None:
        """Create the secrets folder with owner-only access."""
        self.secrets_dir.mkdir(parents=True, exist_ok=True)
        self.secrets_dir.chmod(SECRETS_DIR_MODE)

    def write_secret(self, name: str, value: str) -> None:
        """Store one secret value."""
        self.prepare_secrets()
        write_atomic(self.secrets_dir / name, value, SECRET_MODE)

    def ensure_placeholder(self, name: str) -> None:
        """Create an empty secret file, which means not set, so that Compose can mount it."""
        path = self.secrets_dir / name
        if not path.exists():
            write_atomic(path, "", SECRET_MODE)

    def ensure_secret(self, name: str, value: str) -> bool:
        """Store a generated secret only when none exists; return whether it was created."""
        if self.has_secret(name):
            return False
        self.write_secret(name, value)
        return True
