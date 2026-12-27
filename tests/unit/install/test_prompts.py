from framevory.install.prompts import Questions
from install_support import ScriptedConsole

FRESH = {"storage_access_key": False, "storage_secret_key": False, "ai_default": False}


def test_fresh_install_answers() -> None:
    """A first install asks every question and applies defaults."""
    console = ScriptedConsole(
        [
            "",  # instance name keeps "Framevory"
            "not an address",
            "https://photos.example.com",
            "admin@example.com",
            "Ada",
            "Demo Studio",
            "",  # bundled storage
            "y",  # add a folder
            "/srv/photos/",
            "",
            "",
            "",
            "n",
            "",  # no AI
            "",  # no Google Drive
            "",  # no Microsoft
            "",  # worker concurrency
            "",  # backups on
            "/srv/backups",
            "",
            "",
        ]
    )

    answers = Questions(console, {}, FRESH).all(with_admin=True)

    assert console.replies == []
    assert answers.instance_name == "Framevory"
    assert str(answers.public_url) == "https://photos.example.com/"
    assert answers.admin is not None
    assert answers.admin.slug == "demo-studio"
    assert answers.storage.type == "bundled"
    folder = answers.local_folders[0]
    assert (folder.id, folder.name, folder.host_path) == ("photos", "photos", "/srv/photos")
    assert folder.organizations == ("demo-studio",)
    assert answers.ai.provider is None
    assert answers.backup.enabled
    assert answers.backup.repository == "/srv/backups"
    assert answers.backup.schedule == "0 3 * * *"
    assert any("http:// or https://" in line for line in console.output)


def test_ai_provider_and_invalid_answers_are_asked_again() -> None:
    """Invalid answers repeat their group; secrets are never shown."""
    console = ScriptedConsole(
        [
            "",
            "https://photos.example.com",
            "",  # bundled storage
            "n",
            "2",  # OpenAI
            "",  # default base URL
            "sk-test-key",
            "vision-model",
            "embed-model",
            "",
            "",
            "abc",  # invalid vector size
            "2",
            "",
            "sk-test-key",
            "vision-model",
            "embed-model",
            "",
            "",
            "1536",
            "y",  # Google Drive
            "google-client",
            "google-secret",
            "y",  # Microsoft
            "entra-client",
            "entra-secret",
            "contoso.com",
            "4",
            "n",  # backups off
        ]
    )

    answers = Questions(console, {}, FRESH).all(with_admin=False)

    assert console.replies == []
    assert answers.admin is None
    assert answers.ai.provider == "openai"
    assert answers.ai.base_url is None
    assert answers.ai.api_key is not None
    assert answers.ai.api_key.get_secret_value() == "sk-test-key"
    assert answers.ai.models.embedding_dimensions == 1536
    assert answers.connectors is not None
    google, entra = answers.connectors.google_drive, answers.connectors.microsoft
    assert google is not None
    assert google.client_id == "google-client"
    assert google.client_secret is not None
    assert google.client_secret.get_secret_value() == "google-secret"
    assert entra is not None
    assert (entra.client_id, entra.tenant) == ("entra-client", "contoso.com")
    assert any(
        "https://photos.example.com/api/v1/connectors/oauth/callback" in line
        for line in console.output
    )
    assert not any("google-secret" in line for line in console.output + console.prompts)
    assert answers.worker_concurrency == 4
    assert not answers.backup.enabled
    assert any("Please answer these questions again" in line for line in console.output)
    assert not any("sk-test-key" in line for line in console.output + console.prompts)


def test_stored_secrets_and_earlier_answers_are_defaults() -> None:
    """Earlier answers and stored secrets let Enter keep everything."""
    defaults = {
        "instance_name": "Studio",
        "public_url": "https://photos.example.com",
        "storage": {
            "type": "s3",
            "endpoint": "https://s3.example.com",
            "region": "eu-west-1",
            "bucket": "media",
            "path_style": True,
        },
        "local_folders": [{"id": "a", "name": "A", "host_path": "/srv/a", "organizations": []}],
        "ai": {"keep": True},
        "connectors": {"google_drive": {"client_id": "google-client"}},
        "worker_concurrency": 3,
        "backup": {"enabled": True, "repository": "/srv/backups", "schedule": "0 4 * * *"},
    }
    stored = {
        "storage_access_key": True,
        "storage_secret_key": True,
        "backup_target": True,
        "google_drive_client_secret": True,
    }
    console = ScriptedConsole([""] * 2 + [""] * 7 + ["", "n"] + [""] * 5 + [""] * 5)

    answers = Questions(console, defaults, stored).all(with_admin=False)

    assert console.replies == []
    assert answers.storage.type == "s3"
    assert answers.storage.access_key is None
    assert [folder.id for folder in answers.local_folders] == ["a"]
    assert answers.ai.keep
    assert answers.connectors is not None
    assert answers.connectors.google_drive is not None
    assert answers.connectors.google_drive.client_id == "google-client"
    assert answers.connectors.google_drive.client_secret is None
    assert answers.connectors.microsoft is None
    assert answers.worker_concurrency == 3
    assert answers.backup.schedule == "0 4 * * *"


def test_provider_without_embeddings_offers_a_second_one() -> None:
    """Search can use a second provider when the first one has no embedding models."""
    console = ScriptedConsole(
        [
            "",
            "https://photos.example.com",
            "",  # bundled storage
            "n",
            "4",  # Anthropic
            "",
            "sk-main-key",
            "chat-model",
            "chat-model",
            "2",  # OpenAI for search
            "",
            "sk-search-key",
            "embed-model",
            "1536",
            "n",
            "n",
            "",
            "n",  # backups off
        ]
    )

    answers = Questions(console, {}, FRESH).all(with_admin=False)

    assert console.replies == []
    assert answers.ai.provider == "anthropic"
    search = answers.ai.search
    assert search is not None
    assert search.provider == "openai"
    assert (search.model, search.dimensions) == ("embed-model", 1536)
    assert search.api_key is not None
    assert search.api_key.get_secret_value() == "sk-search-key"
    assert any("compares only a limited number" in line for line in console.output)
    assert not any("sk-search-key" in line for line in console.output + console.prompts)
