import os
import stat
from pathlib import Path
from typing import Any

import pytest
import yaml

from framevory.config.loader import parse_config
from framevory.config.schema import AiTasksConfig
from framevory.install.files import GENERATED_SECRETS, OPTIONAL_SECRETS, InstallDir
from framevory.install.render import InstallError, render
from install_support import OPENAI_AI, TWO_PROVIDERS, answers, install

POSIX = pytest.mark.skipif(os.name == "nt", reason="file modes need POSIX")


@pytest.fixture
def folder(tmp_path: Path) -> InstallDir:
    """Return an empty installation folder."""
    return InstallDir(tmp_path / "install")


def config_of(folder: InstallDir) -> dict[str, Any]:
    """Read the written configuration."""
    raw = folder.read_config()
    assert raw is not None
    return raw


def test_fresh_install_writes_valid_files(folder: InstallDir) -> None:
    """A first install writes a valid configuration, settings and secrets."""
    _, created = install(folder)

    config = parse_config(config_of(folder))
    assert str(config.instance.public_url) == "https://photos.example.com/"
    assert str(config.storage.managed.endpoint) == "http://rustfs:9000/"
    assert config.ai.tasks == AiTasksConfig()
    assert not config.backup.enabled
    env = folder.read_env()
    assert env["COMPOSE_PROFILES"] == "bundled-storage"
    assert env["FRAMEVORY_SITE_ADDRESS"] == "photos.example.com"
    assert env["FRAMEVORY_BACKUP_DIR"] == "./backup/repository"
    assert env["FRAMEVORY_WORKER_CONCURRENCY"] == "2"
    assert set(created) == {*GENERATED_SECRETS, "storage_access_key", "storage_secret_key"}
    assert not folder.media_compose_path.exists()
    for name in OPTIONAL_SECRETS:
        assert (folder.secrets_dir / name).is_file()
        assert not folder.has_secret(name)


@POSIX
def test_file_modes(folder: InstallDir) -> None:
    """Settings and the secrets folder are private; the configuration is readable."""
    install(folder)

    def mode(path: Path) -> int:
        return stat.S_IMODE(path.stat().st_mode)

    assert mode(folder.env_path) == 0o600
    assert mode(folder.config_path) == 0o644
    assert mode(folder.secrets_dir) == 0o700
    assert mode(folder.secrets_dir / "db_owner_password") == 0o644


def test_rerun_keeps_secrets_and_other_settings(folder: InstallDir) -> None:
    """A rerun keeps secrets, unmanaged settings and unmanaged Compose values."""
    install(folder)
    password = folder.read_secret("db_owner_password")
    raw = config_of(folder)
    raw["sharing"] = {"session_minutes": 30}
    folder.config_path.write_text(yaml.safe_dump(raw), encoding="utf-8")
    folder.env_path.write_text(
        folder.env_path.read_text(encoding="utf-8") + "FRAMEVORY_VERSION=1.2.3\n", encoding="utf-8"
    )

    _, created = install(folder, instance_name="Renamed")

    assert created == []
    assert folder.read_secret("db_owner_password") == password
    config = config_of(folder)
    assert config["sharing"] == {"session_minutes": 30}
    assert config["instance"]["name"] == "Renamed"
    assert folder.read_env()["FRAMEVORY_VERSION"] == "1.2.3"


def test_invalid_existing_configuration_is_refused(folder: InstallDir) -> None:
    """An existing configuration with unknown keys stops the render."""
    folder.root.mkdir(parents=True)
    folder.config_path.write_text("schema_version: 1\nunknown: true\n", encoding="utf-8")

    with pytest.raises(InstallError):
        render(answers(), folder)


def test_external_storage_needs_keys_once(folder: InstallDir) -> None:
    """External storage needs keys on the first install only."""
    storage: dict[str, Any] = {
        "type": "s3",
        "endpoint": "https://s3.example.com",
        "bucket": "media-bucket",
        "path_style": False,
    }
    with pytest.raises(InstallError, match=r"storage\.access_key"):
        render(answers(storage=storage), folder)

    install(folder, storage={**storage, "access_key": "AKIA", "secret_key": "SECRET"})
    install(folder, storage=storage)

    assert folder.read_secret("storage_access_key") == "AKIA"
    assert folder.read_env()["COMPOSE_PROFILES"] == ""
    managed = config_of(folder)["storage"]["managed"]
    assert managed["endpoint"] == "https://s3.example.com"
    assert managed["path_style"] is False


def test_local_folders_are_mounted_read_only(folder: InstallDir) -> None:
    """Local folders become read-only mounts and local roots."""
    folders = [{"id": "archive", "name": "Archive", "host_path": "/srv/archive"}]
    install(folder, local_folders=folders)

    media = yaml.safe_load(folder.media_compose_path.read_text(encoding="utf-8"))
    for service in ("api", "worker"):
        assert media["services"][service]["volumes"] == [
            {
                "type": "bind",
                "source": "/srv/archive",
                "target": "/media/archive",
                "read_only": True,
            }
        ]
    roots = config_of(folder)["storage"]["local_roots"]
    assert roots == [
        {"id": "archive", "display_name": "Archive", "path": "/media/archive", "organizations": []}
    ]

    install(folder)

    assert not folder.media_compose_path.exists()


def test_ai_provider_for_each_task(folder: InstallDir) -> None:
    """Each chosen task uses the provider; the key stays in a secret."""
    install(folder, ai=OPENAI_AI)

    ai = config_of(folder)["ai"]
    assert ai["mode"] == "external"
    assert ai["tasks"]["vision"] == {
        "provider": "openai",
        "model": "vision-model",
        "secret_ref": "ai_default",
    }
    assert ai["tasks"]["embedding"]["profile"] == "openai-embed-model-8"
    assert ai["tasks"]["embedding"]["dimensions"] == 8
    assert folder.read_secret("ai_default") == "sk-test-key"
    assert "sk-test-key" not in folder.config_path.read_text(encoding="utf-8")


def test_self_hosted_provider_uses_local_mode(folder: InstallDir) -> None:
    """A self-hosted provider selects the local mode without a key."""
    ollama = {"provider": "ollama", "base_url": "http://ollama:11434/", "models": {"vision": "v"}}
    install(folder, ai=ollama)

    ai = config_of(folder)["ai"]
    assert ai["mode"] == "local"
    assert ai["tasks"]["vision"]["base_url"] == "http://ollama:11434"
    assert "secret_ref" not in ai["tasks"]["vision"]


def test_search_can_use_a_second_provider(folder: InstallDir) -> None:
    """The second key has its own file, which only the API and the worker mount."""
    install(folder, ai=TWO_PROVIDERS)

    ai = config_of(folder)["ai"]
    assert ai["mode"] == "external"
    assert ai["tasks"]["vision"]["secret_ref"] == "ai_default"
    assert ai["tasks"]["embedding"] == {
        "provider": "openai",
        "model": "embed-model",
        "secret_ref": "ai_search",
        "dimensions": 8,
        "profile": "openai-embed-model-8",
    }
    assert folder.read_secret("ai_default") == "sk-main-key"
    assert folder.read_secret("ai_search") == "sk-search-key"
    media = yaml.safe_load(folder.media_compose_path.read_text(encoding="utf-8"))
    assert media["services"] == {
        "api": {"secrets": ["ai_search"]},
        "worker": {"secrets": ["ai_search"]},
    }

    install(folder, ai={"provider": "anthropic", "models": TWO_PROVIDERS["models"]})

    assert not folder.media_compose_path.exists()


def test_second_provider_needs_its_own_key(folder: InstallDir) -> None:
    """The key of the first provider does not serve the second one."""
    search = {key: value for key, value in TWO_PROVIDERS["search"].items() if key != "api_key"}

    with pytest.raises(InstallError, match=r"ai\.search\.api_key"):
        render(answers(ai={**TWO_PROVIDERS, "search": search}), folder)


def test_hosted_and_own_providers_use_hybrid_mode(folder: InstallDir) -> None:
    """A hosted provider together with an own server needs the hybrid mode."""
    search = {
        "provider": "ollama",
        "base_url": "http://ollama:11434",
        "model": "embed-model",
        "dimensions": 8,
    }

    install(folder, ai={**TWO_PROVIDERS, "search": search})

    ai = config_of(folder)["ai"]
    assert ai["mode"] == "hybrid"
    assert "secret_ref" not in ai["tasks"]["embedding"]


def test_same_model_keeps_task_limits(folder: InstallDir) -> None:
    """Limits of a task stay when its provider and model stay."""
    install(folder, ai=OPENAI_AI)
    raw = config_of(folder)
    raw["ai"]["tasks"]["vision"]["timeout_seconds"] = 90
    folder.config_path.write_text(yaml.safe_dump(raw), encoding="utf-8")

    install(folder, ai={key: value for key, value in OPENAI_AI.items() if key != "api_key"})

    assert config_of(folder)["ai"]["tasks"]["vision"]["timeout_seconds"] == 90


def test_new_embedding_model_becomes_a_candidate(folder: InstallDir) -> None:
    """A new embedding model next to stored vectors becomes the next profile."""
    install(folder, ai=OPENAI_AI)
    models = {**OPENAI_AI["models"], "embedding": "embed-v2", "embedding_dimensions": 16}

    rendered, _ = install(folder, ai={"provider": "openai", "models": models})

    ai = config_of(folder)["ai"]
    assert ai["tasks"]["embedding"]["model"] == "embed-model"
    assert ai["embedding_next"]["profile"] == "openai-embed-v2-16"
    assert any("backfill" in note for note in rendered.notes)


def test_keep_needs_current_ai_settings(folder: InstallDir) -> None:
    """Keeping AI settings needs existing settings."""
    with pytest.raises(InstallError, match="no current AI settings"):
        render(answers(ai={"keep": True}), folder)


def test_no_ai_removes_tasks(folder: InstallDir) -> None:
    """Choosing no AI removes the tasks."""
    install(folder, ai=OPENAI_AI)
    install(folder)

    assert config_of(folder)["ai"]["tasks"] == {}


def test_backup_to_a_host_folder(folder: InstallDir) -> None:
    """A folder repository is mounted and its password is generated once."""
    _, created = install(folder, backup={"enabled": True, "repository": "/srv/backups"})

    assert "backup_password" in created
    assert folder.read_secret("backup_target") == "/repository"
    assert folder.read_env()["FRAMEVORY_BACKUP_DIR"] == "/srv/backups"
    backup = config_of(folder)["backup"]
    assert backup["destination_ref"] == "backup_target"
    assert backup["password_ref"] == "backup_password"
    password = folder.read_secret("backup_password")

    install(folder, backup={"enabled": True})

    assert folder.read_secret("backup_password") == password
    assert folder.read_env()["FRAMEVORY_BACKUP_DIR"] == "/srv/backups"


def test_backup_needs_a_repository(folder: InstallDir) -> None:
    """Backups need a repository on the first install."""
    with pytest.raises(InstallError, match=r"backup\.repository"):
        render(answers(backup={"enabled": True}), folder)


def test_backup_to_s3_needs_keys(folder: InstallDir) -> None:
    """An S3 repository needs keys; a folder removes the key references."""
    backup: dict[str, Any] = {"enabled": True, "repository": "s3:https://s3.example.com/backups"}
    with pytest.raises(InstallError, match=r"backup\.s3_access_key"):
        render(answers(backup=backup), folder)

    install(folder, backup={**backup, "s3_access_key": "KEY", "s3_secret_key": "SECRET"})

    assert folder.read_secret("backup_target") == backup["repository"]
    assert config_of(folder)["backup"]["s3_access_key_ref"] == "backup_s3_access_key"

    install(folder, backup={"enabled": True, "repository": "/srv/backups"})

    assert "s3_access_key_ref" not in config_of(folder)["backup"]


def test_provider_apps_need_their_secret_once(folder: InstallDir) -> None:
    """An app writes its secret to a file that only the API and the worker mount."""
    google = {"client_id": "google-client"}
    with pytest.raises(InstallError, match=r"connectors\.google_drive\.client_secret"):
        render(answers(connectors={"google_drive": google}), folder)

    install(folder, connectors={"google_drive": {**google, "client_secret": "google-secret"}})
    install(folder, connectors={"google_drive": google})
    install(folder)

    name = "google_drive_client_secret"
    assert folder.read_secret(name) == "google-secret"
    config = parse_config(config_of(folder))
    assert config.connectors.google_drive is not None
    assert config.connectors.google_drive.client_secret_ref == name
    assert "google-secret" not in folder.config_path.read_text(encoding="utf-8")
    media = yaml.safe_load(folder.media_compose_path.read_text(encoding="utf-8"))
    assert media == {
        "secrets": {name: {"file": f"${{FRAMEVORY_SECRETS_DIR:-./secrets}}/{name}"}},
        "services": {"api": {"secrets": [name]}, "worker": {"secrets": [name]}},
    }

    install(folder, connectors={})

    assert "connectors" not in config_of(folder)
    assert not folder.media_compose_path.exists()


def test_operator_secret_of_an_app_is_kept(folder: InstallDir) -> None:
    """An app that the operator configured keeps its secret name and its addresses."""
    install(folder)
    raw = config_of(folder)
    raw["connectors"] = {
        "microsoft": {
            "client_id": "old-client",
            "client_secret_ref": "my_entra_secret",
            "graph_url": "https://graph.example.com/v1.0",
        }
    }
    folder.config_path.write_text(yaml.safe_dump(raw), encoding="utf-8")

    install(folder, connectors={"microsoft": {"client_id": "new-client", "tenant": "contoso.com"}})

    assert config_of(folder)["connectors"]["microsoft"] == {
        "client_id": "new-client",
        "client_secret_ref": "my_entra_secret",
        "graph_url": "https://graph.example.com/v1.0",
        "tenant": "contoso.com",
    }
    assert not folder.media_compose_path.exists()
