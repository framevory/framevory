from pathlib import Path
from typing import Any

import pytest

from framevory.install.answers import InstallAnswers
from framevory.install.defaults import current_defaults, stored_secrets
from framevory.install.files import InstallDir
from install_support import OPENAI_AI, TWO_PROVIDERS, answers, install


@pytest.fixture
def folder(tmp_path: Path) -> InstallDir:
    """Return an empty installation folder."""
    return InstallDir(tmp_path / "install")


def test_no_defaults_before_an_install(folder: InstallDir) -> None:
    """A new folder has no defaults and no stored secrets."""
    assert current_defaults(folder) == {}
    assert not any(stored_secrets(folder).values())


def test_defaults_repeat_the_earlier_answers(folder: InstallDir) -> None:
    """Defaults rebuild the earlier answers without secret values."""
    raw: dict[str, Any] = {
        "network": {"http_bind": "127.0.0.1:8080", "https_bind": "8443"},
        "storage": {
            "type": "s3",
            "endpoint": "https://s3.example.com",
            "region": "eu-west-1",
            "bucket": "media-bucket",
            "access_key": "AKIA",
            "secret_key": "SECRET",
        },
        "local_folders": [
            {"id": "archive", "name": "Archive", "host_path": "/srv/a", "organizations": ["demo"]}
        ],
        "ai": OPENAI_AI,
        "connectors": {
            "microsoft": {
                "client_id": "entra-client",
                "client_secret": "entra-secret",
                "tenant": "contoso.com",
            }
        },
        "worker_concurrency": 4,
        "backup": {"enabled": True, "repository": "/srv/backups", "schedule": "30 2 * * *"},
    }
    given = answers(**raw)
    install(folder, **raw)

    defaults = current_defaults(folder)
    again = InstallAnswers.model_validate(defaults)

    assert again.network == given.network
    assert again.storage.model_dump(
        exclude={"access_key", "secret_key"}
    ) == given.storage.model_dump(exclude={"access_key", "secret_key"})
    assert again.local_folders == given.local_folders
    assert again.ai.provider == "openai"
    assert again.ai.models.embedding_profile == "openai-embed-model-8"
    assert defaults["connectors"] == {
        "microsoft": {"client_id": "entra-client", "tenant": "contoso.com"}
    }
    assert again.worker_concurrency == 4
    assert again.backup == given.backup
    assert stored_secrets(folder) == {
        "storage_access_key": True,
        "storage_secret_key": True,
        "ai_default": True,
        "ai_search": False,
        "backup_target": True,
        "backup_s3_access_key": False,
        "google_drive_client_secret": False,
        "microsoft_client_secret": True,
    }
    assert "AKIA" not in str(defaults)
    assert "sk-test-key" not in str(defaults)
    assert "entra-secret" not in str(defaults)


def test_custom_ai_settings_are_kept_as_they_are(folder: InstallDir) -> None:
    """AI settings that the questions cannot express are kept."""
    install(folder, ai=OPENAI_AI)
    models = {**OPENAI_AI["models"], "embedding": "embed-v2"}
    install(folder, ai={"provider": "openai", "models": models})

    assert current_defaults(folder)["ai"] == {"keep": True}


def test_a_second_provider_for_search_is_a_default(folder: InstallDir) -> None:
    """Two providers are offered again, each without its key."""
    install(folder, ai=TWO_PROVIDERS)

    defaults = current_defaults(folder)["ai"]

    assert defaults == {
        "provider": "anthropic",
        "models": {"vision": "chat-model", "assistant": "chat-model"},
        "search": {
            "provider": "openai",
            "model": "embed-model",
            "dimensions": 8,
            "profile": "openai-embed-model-8",
        },
    }
    assert stored_secrets(folder)["ai_search"]
    install(folder, ai=defaults)
    assert current_defaults(folder)["ai"] == defaults


def test_other_secrets_keep_the_ai_settings(folder: InstallDir) -> None:
    """A key that the installer does not store keeps the settings as they are."""
    install(folder, ai=TWO_PROVIDERS)
    text = folder.config_path.read_text(encoding="utf-8")
    folder.config_path.write_text(text.replace("ai_search", "my_own_key"), encoding="utf-8")

    assert current_defaults(folder)["ai"] == {"keep": True}


def test_remote_repository_with_credentials_stays_hidden(folder: InstallDir) -> None:
    """A repository address with credentials is not shown."""
    install(folder, backup={"enabled": True, "repository": "rest:https://user:pw@host/repo"})

    assert current_defaults(folder)["backup"]["repository"] is None
    assert stored_secrets(folder)["backup_target"]


def test_explicit_site_address_is_a_default(folder: InstallDir) -> None:
    """An explicit site address is offered again."""
    install(folder, network={"site_address": "photos.internal"})

    assert current_defaults(folder)["network"]["site_address"] == "photos.internal"
