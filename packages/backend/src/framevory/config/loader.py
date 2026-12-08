import os
from collections.abc import Mapping
from pathlib import Path

import yaml
from pydantic import ValidationError

from framevory.config.schema import SCHEMA_VERSION, FramevoryConfig

DEFAULT_CONFIG_PATH = Path("/etc/framevory/framevory.yaml")


class ConfigError(Exception):
    """Raised when the configuration is missing or invalid."""


def config_path_from_env(environ: Mapping[str, str] = os.environ) -> Path:
    """Return the configuration path selected by FRAMEVORY_CONFIG."""
    return Path(environ.get("FRAMEVORY_CONFIG", str(DEFAULT_CONFIG_PATH)))


def load_config(path: Path) -> FramevoryConfig:
    """Read and validate a YAML configuration file."""
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise ConfigError(f"Cannot read configuration file {path}: {exc.strerror}") from exc
    try:
        raw = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise ConfigError(f"Invalid YAML in configuration file {path}") from exc
    return parse_config(raw)


def parse_config(raw: object) -> FramevoryConfig:
    """Check the schema version and validate parsed configuration data."""
    if not isinstance(raw, dict):
        raise ConfigError("Configuration root must be a mapping")
    version = raw.get("schema_version")
    if version != SCHEMA_VERSION:
        raise ConfigError(f"Unsupported schema_version {version!r}; expected {SCHEMA_VERSION}")
    try:
        return FramevoryConfig.model_validate(raw)
    except ValidationError as exc:
        raise ConfigError(_describe_errors(exc)) from exc


def _describe_errors(exc: ValidationError) -> str:
    """Render validation errors without echoing input values."""
    lines = [
        f"{'.'.join(str(part) for part in error['loc'])}: {error['msg']}"
        for error in exc.errors(include_input=False, include_url=False)
    ]
    return "Invalid configuration:\n" + "\n".join(lines)
