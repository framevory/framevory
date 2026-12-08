import os
import re
from collections.abc import Mapping
from pathlib import Path

from pydantic import SecretStr

DEFAULT_SECRETS_DIR = Path("/run/secrets")
SECRET_REF_PATTERN = re.compile(r"[a-z][a-z0-9_]{0,63}")
ENV_PREFIX = "FRAMEVORY_SECRET_"


class SecretNotFoundError(LookupError):
    """Raised when a secret reference has no value."""


class SecretResolver:
    """Resolve secret references from mounted files first, then environment variables."""

    def __init__(
        self,
        secrets_dir: Path | None = None,
        environ: Mapping[str, str] | None = None,
    ) -> None:
        self._environ = os.environ if environ is None else environ
        default_dir = self._environ.get("FRAMEVORY_SECRETS_DIR", str(DEFAULT_SECRETS_DIR))
        self._secrets_dir = secrets_dir or Path(default_dir)

    def resolve(self, ref: str) -> SecretStr:
        """Return the non-empty value of a secret reference."""
        if not SECRET_REF_PATTERN.fullmatch(ref):
            raise ValueError(f"Invalid secret reference name: {ref!r}")
        value = self._read_file(ref)
        if value is None:
            value = self._environ.get(ENV_PREFIX + ref.upper())
        if not value:
            raise SecretNotFoundError(ref)
        return SecretStr(value)

    def _read_file(self, ref: str) -> str | None:
        """Read a secret file without its trailing newline."""
        path = self._secrets_dir / ref
        if not path.is_file():
            return None
        return path.read_text(encoding="utf-8").rstrip("\r\n")
