from pathlib import Path

import pytest

from framevory.config.secrets import SecretNotFoundError, SecretResolver


def test_file_secret_wins_over_environment(tmp_path: Path) -> None:
    """A mounted secret file takes priority over the environment."""
    (tmp_path / "db_password").write_text("from-file\n", encoding="utf-8")
    resolver = SecretResolver(tmp_path, {"FRAMEVORY_SECRET_DB_PASSWORD": "from-env"})
    assert resolver.resolve("db_password").get_secret_value() == "from-file"


def test_environment_secret_is_used_without_file(tmp_path: Path) -> None:
    """The environment supplies secrets that have no file."""
    resolver = SecretResolver(tmp_path, {"FRAMEVORY_SECRET_API_KEY": "from-env"})
    assert resolver.resolve("api_key").get_secret_value() == "from-env"


def test_missing_secret_raises(tmp_path: Path) -> None:
    """An unknown reference raises SecretNotFoundError."""
    with pytest.raises(SecretNotFoundError):
        SecretResolver(tmp_path, {}).resolve("absent")


def test_empty_secret_is_treated_as_missing(tmp_path: Path) -> None:
    """An empty secret file is not a valid secret."""
    (tmp_path / "empty").write_text("\n", encoding="utf-8")
    with pytest.raises(SecretNotFoundError):
        SecretResolver(tmp_path, {}).resolve("empty")


@pytest.mark.parametrize("ref", ["../etc/passwd", "UPPER", "with-dash", ""])
def test_invalid_reference_names_are_rejected(tmp_path: Path, ref: str) -> None:
    """Reference names cannot escape the secrets directory."""
    with pytest.raises(ValueError, match="Invalid secret reference"):
        SecretResolver(tmp_path, {}).resolve(ref)


def test_secret_value_is_masked_in_repr(tmp_path: Path) -> None:
    """Resolved secrets do not appear in their representation."""
    (tmp_path / "token").write_text("hidden-value", encoding="utf-8")
    secret = SecretResolver(tmp_path, {}).resolve("token")
    assert "hidden-value" not in repr(secret)
