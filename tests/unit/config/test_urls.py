from pathlib import Path

from framevory.config.schema import RedisConfig
from framevory.config.secrets import SecretResolver
from framevory.config.urls import redis_url


def test_redis_url_escapes_password(tmp_path: Path) -> None:
    """Reserved characters in the password are percent-encoded."""
    (tmp_path / "redis_password").write_text("p@ss/word:1", encoding="utf-8")
    url = redis_url(RedisConfig(), SecretResolver(tmp_path, {}))
    assert url == "redis://:p%40ss%2Fword%3A1@redis:6379/0"


def test_redis_url_without_password(tmp_path: Path) -> None:
    """A null password reference produces an unauthenticated URL."""
    url = redis_url(
        RedisConfig(password_ref=None, host="cache", db=2), SecretResolver(tmp_path, {})
    )
    assert url == "redis://cache:6379/2"
