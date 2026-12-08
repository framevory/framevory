from pathlib import Path
from typing import Any

import pytest

from framevory.ai.registry import ProviderName
from framevory.config.loader import ConfigError, config_path_from_env, load_config, parse_config
from framevory.config.schema import Registration

MINIMAL: dict[str, Any] = {
    "schema_version": 1,
    "instance": {"public_url": "https://media.example.com"},
}


def test_example_config_is_valid(repo_root: Path) -> None:
    """The shipped example configuration validates."""
    config = load_config(repo_root / "deploy/config/framevory.example.yaml")
    assert config.ai.tasks.vision is not None
    assert config.ai.tasks.vision.provider is ProviderName.OPENAI
    assert config.backup.destination_ref == "backup_target"


def test_minimal_config_applies_safe_defaults() -> None:
    """Defaults keep telemetry off and registration by invitation."""
    config = parse_config(MINIMAL)
    assert config.instance.telemetry is False
    assert config.instance.registration is Registration.INVITATION
    assert config.storage.managed.bucket == "framevory-media"
    assert config.ai.tasks.vision is None


def test_unknown_key_is_rejected() -> None:
    """Unknown keys fail validation."""
    with pytest.raises(ConfigError, match=r"instance\.colour"):
        parse_config({**MINIMAL, "instance": {**MINIMAL["instance"], "colour": "blue"}})


@pytest.mark.parametrize("version", [None, 0, 2, "1"])
def test_unsupported_schema_version_is_rejected(version: object) -> None:
    """Only schema version 1 is accepted."""
    with pytest.raises(ConfigError, match="schema_version"):
        parse_config({**MINIMAL, "schema_version": version})


def test_error_message_does_not_echo_values() -> None:
    """Validation errors never include the rejected input."""
    leaked = "sk-should-never-appear"
    with pytest.raises(ConfigError) as caught:
        parse_config({**MINIMAL, "security": {"secret_key_ref": leaked}})
    assert leaked not in str(caught.value)


def test_enabled_backup_requires_destination() -> None:
    """Enabled backups need a destination reference."""
    with pytest.raises(ConfigError, match="destination_ref"):
        parse_config({**MINIMAL, "backup": {"enabled": True}})


def test_non_mapping_root_is_rejected() -> None:
    """A YAML list at the root is invalid."""
    with pytest.raises(ConfigError, match="mapping"):
        parse_config(["schema_version", 1])


def test_missing_file_is_reported(tmp_path: Path) -> None:
    """A missing file raises a configuration error."""
    with pytest.raises(ConfigError, match="Cannot read"):
        load_config(tmp_path / "absent.yaml")


def test_invalid_yaml_is_reported(tmp_path: Path) -> None:
    """Malformed YAML raises a configuration error."""
    path = tmp_path / "broken.yaml"
    path.write_text("instance: [unclosed", encoding="utf-8")
    with pytest.raises(ConfigError, match="Invalid YAML"):
        load_config(path)


def test_config_path_comes_from_environment() -> None:
    """FRAMEVORY_CONFIG overrides the default path."""
    assert config_path_from_env({"FRAMEVORY_CONFIG": "/srv/x.yaml"}) == Path("/srv/x.yaml")
    assert config_path_from_env({}) == Path("/etc/framevory/framevory.yaml")
