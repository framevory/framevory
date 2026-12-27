from typing import Any

import pytest
from pydantic import ValidationError

from framevory.install.answers import (
    AiAnswers,
    BackupAnswers,
    InstallAnswers,
    LocalFolderAnswers,
    slug_of,
)
from install_support import BASE, answers

SEARCH = {"provider": "openai", "model": "m", "dimensions": 8}


def folder(path: str, folder_id: str = "photos") -> dict[str, Any]:
    """Return one local folder answer."""
    return {"id": folder_id, "name": "Photos", "host_path": path}


def test_folder_path_is_normalized() -> None:
    """Trailing and double slashes are removed from host folders."""
    assert LocalFolderAnswers.model_validate(folder("/srv//photos/")).host_path == "/srv/photos"


@pytest.mark.parametrize(
    "path", ["srv/photos", "/", "/etc/photos", "/opt/framevory/data", "/var/lib/docker", "/a/../b"]
)
def test_folder_path_refuses_system_and_relative_folders(path: str) -> None:
    """Relative, root, system and Framevory folders are refused."""
    with pytest.raises(ValidationError):
        LocalFolderAnswers.model_validate(folder(path))


def test_folder_ids_and_paths_are_unique() -> None:
    """Two folders cannot share an id or a host path."""
    with pytest.raises(ValidationError, match="unique"):
        answers(local_folders=[folder("/srv/a"), folder("/srv/b")])
    with pytest.raises(ValidationError, match="unique"):
        answers(local_folders=[folder("/srv/a"), folder("/srv/a", "other")])


@pytest.mark.parametrize(
    ("ai", "message"),
    [
        ({"models": {"vision": "model"}}, "choose a provider"),
        ({"provider": "ollama", "models": {"vision": "model"}}, "base_url is required"),
        ({"provider": "openai"}, "at least one task"),
        ({"provider": "anthropic", "models": {"embedding": "model"}}, "does not support"),
        ({"provider": "openai", "models": {"embedding": "model"}}, "embedding_dimensions"),
        ({"keep": True, "provider": "openai", "models": {"vision": "m"}}, "not both"),
        ({"search": SEARCH}, "choose a provider"),
        (
            {
                "provider": "openai",
                "models": {"embedding": "m", "embedding_dimensions": 8},
                "search": SEARCH,
            },
            "one embedding model",
        ),
        (
            {
                "provider": "anthropic",
                "models": {"vision": "m"},
                "search": {**SEARCH, "provider": "anthropic"},
            },
            "does not support",
        ),
    ],
)
def test_ai_answers_refuse_incomplete_choices(ai: dict[str, Any], message: str) -> None:
    """AI answers need a provider, its base URL, supported tasks and vector sizes."""
    with pytest.raises(ValidationError, match=message):
        AiAnswers.model_validate(ai)


def test_self_hosted_provider_with_base_url() -> None:
    """A self-hosted provider needs no key."""
    ai = AiAnswers.model_validate(
        {"provider": "ollama", "base_url": "http://ollama:11434", "models": {"vision": "llava"}}
    )
    assert ai.api_key is None


@pytest.mark.parametrize(
    "repository", ["/srv/backups", "s3:https://s3.example.com/bucket", "rest:https://host/repo"]
)
def test_backup_repository_accepts_folders_and_remote_addresses(repository: str) -> None:
    """Absolute folders and s3: or rest: addresses are repositories."""
    assert BackupAnswers(repository=repository).repository == repository


@pytest.mark.parametrize("repository", ["backups", "/etc/backups", "/srv/../etc"])
def test_backup_repository_refuses_other_values(repository: str) -> None:
    """Relative, system and escaping folders are refused."""
    with pytest.raises(ValidationError):
        BackupAnswers(repository=repository)


def test_backup_schedule_must_suit_a_timer() -> None:
    """A schedule with day of month and day of week is refused."""
    with pytest.raises(ValidationError, match="not both"):
        BackupAnswers(schedule="0 3 1 * 1")


@pytest.mark.parametrize(
    ("url", "network", "expected"),
    [
        ("https://photos.example.com", {}, "photos.example.com"),
        ("http://photos.example.com", {}, ":80"),
        ("https://photos.example.com", {"site_address": "photos.internal"}, "photos.internal"),
    ],
)
def test_site_address(url: str, network: dict[str, str], expected: str) -> None:
    """HTTPS uses the domain, HTTP uses port 80, an explicit address wins."""
    assert answers(public_url=url, network=network).site_address == expected


def test_unknown_keys_are_refused() -> None:
    """Answers with unknown keys are refused."""
    with pytest.raises(ValidationError):
        InstallAnswers.model_validate({**BASE, "extra": True})


@pytest.mark.parametrize(
    ("name", "slug"), [("Demo Studio", "demo-studio"), ("  ¡Fotos!  ", "fotos"), ("***", "main")]
)
def test_slug_of(name: str, slug: str) -> None:
    """Display names become slugs."""
    assert slug_of(name) == slug
