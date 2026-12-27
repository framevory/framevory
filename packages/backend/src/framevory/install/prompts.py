import getpass
from collections.abc import Callable, Sequence
from functools import partial
from typing import Any, Protocol

from pydantic import AnyHttpUrl, BaseModel, TypeAdapter, ValidationError

from framevory.ai.registry import PROVIDERS, AiTask, ProviderName
from framevory.config.schema import DEFAULT_ENTRA_TENANT
from framevory.install.answers import (
    MODEL_TASKS,
    AdminAnswers,
    AiAnswers,
    BackupAnswers,
    ConnectorAnswers,
    InstallAnswers,
    LocalFolderAnswers,
    StorageAnswers,
    slug_of,
)

TASK_LABELS = {
    AiTask.VISION: "image descriptions",
    AiTask.EMBEDDING: "search embeddings",
    AiTask.ASSISTANT: "the search assistant",
    AiTask.TRANSCRIPTION: "transcription",
}
PUBLIC_URL = TypeAdapter(AnyHttpUrl)
PROVIDER_LABELS = {
    ProviderName.OPENAI: "OpenAI",
    ProviderName.GEMINI: "Google Gemini",
    ProviderName.ANTHROPIC: "Anthropic",
    ProviderName.OLLAMA: "Ollama (self-hosted)",
    ProviderName.VLLM: "vLLM (self-hosted)",
    ProviderName.XAI: "xAI",
    ProviderName.META: "Meta",
    ProviderName.MISTRAL: "Mistral",
    ProviderName.DEEPSEEK: "DeepSeek",
    ProviderName.OPENROUTER: "OpenRouter",
}
CLOUD_LABELS = {"google_drive": "Google Drive", "microsoft": "OneDrive and SharePoint"}
CALLBACK_PATH = "/api/v1/connectors/oauth/callback"


class Console(Protocol):
    """Questions and messages in a terminal."""

    def ask(self, prompt: str) -> str:
        """Read one line."""
        ...

    def secret(self, prompt: str) -> str:
        """Read one line without showing it."""
        ...

    def say(self, text: str = "") -> None:
        """Show a message."""
        ...


class TerminalConsole:
    """The real terminal."""

    def ask(self, prompt: str) -> str:
        """Read one line."""
        return input(prompt)

    def secret(self, prompt: str) -> str:
        """Read one line without showing it."""
        return getpass.getpass(prompt)

    def say(self, text: str = "") -> None:
        """Show a message."""
        print(text, flush=True)


def errors_of(exc: ValidationError) -> list[str]:
    """Describe validation errors without the values that were entered."""
    lines = []
    for error in exc.errors(include_input=False, include_url=False):
        location = ".".join(str(part) for part in error["loc"])
        lines.append(f"{location}: {error['msg']}" if location else str(error["msg"]))
    return lines


class Questions:
    """Ask for installation answers, with the values of an earlier install as defaults."""

    def __init__(self, console: Console, defaults: dict[str, Any], stored: dict[str, bool]) -> None:
        self._console = console
        self._defaults = defaults
        self._stored = stored

    def text(self, label: str, default: Any = None, *, required: bool = True) -> str | None:
        """Ask for a line of text; Enter keeps the default."""
        suffix = f" [{default}]" if default not in (None, "") else ""
        while True:
            value = self._console.ask(f"{label}{suffix}: ").strip()
            if value:
                return value
            if default not in (None, ""):
                return str(default)
            if not required:
                return None
            self._console.say("Enter a value.")

    def yes(self, label: str, default: bool) -> bool:
        """Ask a yes or no question."""
        hint = "Y/n" if default else "y/N"
        while True:
            value = self._console.ask(f"{label} [{hint}]: ").strip().lower()
            if not value:
                return default
            if value in ("y", "yes", "n", "no"):
                return value.startswith("y")
            self._console.say("Answer y or n.")

    def choice(self, label: str, options: Sequence[tuple[str, str]], default: str) -> str:
        """Ask for one option of a numbered list."""
        self._console.say(label)
        for number, (_, text) in enumerate(options, start=1):
            self._console.say(f"  {number}) {text}")
        keys = [key for key, _ in options]
        default_number = keys.index(default) + 1 if default in keys else 1
        while True:
            value = self.text("Choose a number", default_number)
            if value and value.isdigit() and 1 <= int(value) <= len(options):
                return keys[int(value) - 1]
            self._console.say(f"Enter a number from 1 to {len(options)}.")

    def secret(self, label: str, stored: bool) -> str | None:
        """Ask for a secret; Enter keeps a stored one."""
        hint = " (stored; press Enter to keep it)" if stored else ""
        while True:
            value = self._console.secret(f"{label}{hint}: ").strip()
            if value or stored:
                return value or None
            self._console.say("Enter a value.")

    def section[M: BaseModel](self, ask: Callable[[], dict[str, Any]], model: type[M]) -> M:
        """Repeat a group of questions until its answers are valid."""
        while True:
            try:
                return model.model_validate(ask())
            except ValidationError as exc:
                for line in errors_of(exc):
                    self._console.say(f"  {line}")
                self._console.say("Please answer these questions again.")

    def instance(self) -> dict[str, Any]:
        """Ask for the name and address of the instance."""
        self._console.say("\nInstance")
        name = self.text("Name of this Framevory", self._defaults.get("instance_name", "Framevory"))
        self._console.say(
            "The public address is the URL that people open, for example "
            "https://photos.example.com. With https, Caddy gets a certificate automatically; "
            "ports 80 and 443 must be reachable."
        )
        while True:
            url = self.text("Public address", self._defaults.get("public_url"))
            try:
                PUBLIC_URL.validate_python(url)
            except ValidationError:
                self._console.say("Enter an address that starts with http:// or https://.")
            else:
                return {"instance_name": name, "public_url": url}

    def storage(self) -> dict[str, Any]:
        """Ask where managed media is stored."""
        current = self._defaults.get("storage") or {}
        self._console.say("\nStorage")
        kind = self.choice(
            "Where do uploads and previews go?",
            [("bundled", "Bundled storage on this server (RustFS)"), ("s3", "An S3 bucket")],
            current.get("type", "bundled"),
        )
        if kind == "bundled":
            return {"type": "bundled", "bucket": current.get("bucket", "framevory-media")}
        return {
            "type": "s3",
            "endpoint": self.text("S3 endpoint URL", current.get("endpoint")),
            "region": self.text("Region", current.get("region", "us-east-1")),
            "bucket": self.text("Bucket", current.get("bucket")),
            "path_style": self.yes("Use path-style addresses", current.get("path_style", True)),
            "access_key": self.secret("Access key", self._stored.get("storage_access_key", False)),
            "secret_key": self.secret("Secret key", self._stored.get("storage_secret_key", False)),
        }

    def folders(self, organization: str | None) -> list[LocalFolderAnswers]:
        """Ask for server folders that Framevory indexes read-only."""
        self._console.say("\nServer folders")
        self._console.say(
            "Framevory can index photo folders on this server without changing them. "
            "Their files are not part of Framevory backups."
        )
        folders: list[LocalFolderAnswers] = []
        for current in self._defaults.get("local_folders") or []:
            if self.yes(f"Keep the folder {current['host_path']}", True):
                folders.append(LocalFolderAnswers.model_validate(current))
        while self.yes("Add a server folder", False):

            def ask() -> dict[str, Any]:
                path = self.text("Folder path on this server")
                name = self.text("Name shown in Framevory", (path or "").rstrip("/").split("/")[-1])
                ids = self.text("Short id (letters, digits, dashes)", slug_of(name or ""))
                orgs = self.text(
                    "Organizations that may use it (slugs, comma separated)",
                    organization or "",
                    required=False,
                )
                slugs = [item.strip() for item in (orgs or "").split(",") if item.strip()]
                return {"id": ids, "name": name, "host_path": path, "organizations": slugs}

            folders.append(self.section(ask, LocalFolderAnswers))
        return folders

    def ai(self) -> dict[str, Any]:
        """Ask for one AI provider and a model per task."""
        current = self._defaults.get("ai") or {}
        self._console.say("\nAI")
        self._console.say(
            "Framevory can describe images and search by meaning with an AI provider. "
            "Images and text go to the provider that you choose. You can add AI later."
        )
        options = [("none", "No AI for now")]
        if current.get("keep"):
            options.insert(0, ("keep", "Keep the current AI settings"))
        options += [(str(name), label) for name, label in PROVIDER_LABELS.items()]
        default = "keep" if current.get("keep") else current.get("provider", "none")
        provider = self.choice("Which AI provider?", options, default)
        if provider == "keep":
            return {"keep": True}
        if provider == "none":
            return {}
        info = PROVIDERS[ProviderName(provider)]
        same = current.get("provider") == provider
        models: dict[str, Any] = dict(current.get("models") or {}) if same else {}
        answers = self._provider(provider, current, "ai_default")
        self._console.say(
            "Enter the exact model name for each task. Leave a task empty to skip it."
        )
        chosen: dict[str, Any] = {}
        for task in MODEL_TASKS:
            if task in info.tasks:
                model = self.text(
                    f"Model for {TASK_LABELS[task]}", models.get(task.value), required=False
                )
                if model:
                    chosen[task.value] = model
        if chosen.get("embedding"):
            chosen["embedding_dimensions"] = self.text(
                "Vector size of the embedding model", models.get("embedding_dimensions")
            )
            if models.get("embedding") == chosen["embedding"] and models.get("embedding_profile"):
                chosen["embedding_profile"] = models["embedding_profile"]
        answers["models"] = chosen
        if AiTask.EMBEDDING not in info.tasks:
            answers["search"] = self._search(current.get("search") or {})
        return answers

    def _provider(self, provider: str, current: dict[str, Any], secret: str) -> dict[str, Any]:
        """Ask for the address and the key of an AI provider."""
        info = PROVIDERS[ProviderName(provider)]
        same = current.get("provider") == provider
        answers: dict[str, Any] = {"provider": provider}
        base_url = self.text(
            "Base URL of the provider",
            current.get("base_url") if same else info.default_base_url,
            required=info.default_base_url is None,
        )
        if base_url and base_url != info.default_base_url:
            answers["base_url"] = base_url
        if info.requires_key:
            answers["api_key"] = self.secret("API key", same and self._stored.get(secret, False))
        return answers

    def _search(self, current: dict[str, Any]) -> dict[str, Any] | None:
        """Ask for a second provider when the first one has no embedding models."""
        self._console.say(
            "This provider has no embedding model. Search then compares only a limited number "
            "of files with the AI model. For a large library, add a provider for search."
        )
        options = [("none", "No second provider")]
        options += [
            (str(name), label)
            for name, label in PROVIDER_LABELS.items()
            if AiTask.EMBEDDING in PROVIDERS[name].tasks
        ]
        provider = self.choice(
            "Which provider for search by meaning?", options, current.get("provider", "none")
        )
        if provider == "none":
            return None
        answers = self._provider(provider, current, "ai_search")
        known = current if current.get("provider") == provider else {}
        label = f"Model for {TASK_LABELS[AiTask.EMBEDDING]}"
        answers["model"] = self.text(label, known.get("model"))
        answers["dimensions"] = self.text(
            "Vector size of the embedding model", known.get("dimensions")
        )
        if known.get("model") == answers["model"] and known.get("profile"):
            answers["profile"] = known["profile"]
        return answers

    def connectors(self, public_url: str) -> dict[str, Any]:
        """Ask for the OAuth apps of the cloud drives."""
        current = self._defaults.get("connectors") or {}
        self._console.say("\nCloud drives")
        self._console.say(
            "Framevory can read folders of Google Drive, OneDrive and SharePoint. Each service "
            "needs an OAuth app that you register. You can add the apps later on the Sources "
            f"page. The redirect address of the app is {public_url.rstrip('/')}{CALLBACK_PATH}"
        )
        answers: dict[str, Any] = {}
        for provider, label in CLOUD_LABELS.items():
            app = current.get(provider) or {}
            if not self.yes(f"Set up {label}", bool(app)):
                continue
            client_id = self.text("Client ID", app.get("client_id"))
            stored = self._stored.get(f"{provider}_client_secret", False)
            answers[provider] = {
                "client_id": client_id,
                "client_secret": self.secret(
                    "Client secret", stored and client_id == app.get("client_id")
                ),
            }
            if provider == "microsoft":
                answers[provider]["tenant"] = self.text(
                    "Tenant", app.get("tenant", DEFAULT_ENTRA_TENANT)
                )
        return answers

    def backup(self) -> dict[str, Any]:
        """Ask for scheduled backups."""
        current = self._defaults.get("backup") or {}
        self._console.say("\nBackups")
        self._console.say(
            "Backups hold the database, configuration, keys and uploaded media, encrypted. "
            "Use a folder on another disk or an S3 bucket."
        )
        if not self.yes("Turn on scheduled backups", current.get("enabled", True)):
            return {"enabled": False, "repository": current.get("repository")}
        stored = self._stored.get("backup_target", False)
        repository = self.text(
            "Backup folder on this server, or an s3: address",
            current.get("repository"),
            required=not stored,
        )
        answers: dict[str, Any] = {
            "enabled": True,
            "repository": repository,
            "schedule": self.text(
                "Schedule (cron: minute hour day month weekday)",
                current.get("schedule", "0 3 * * *"),
            ),
            "retention_days": self.text("Keep backups for days", current.get("retention_days", 14)),
        }
        if repository and repository.startswith("s3:"):
            keys = self._stored.get("backup_s3_access_key", False)
            answers["s3_access_key"] = self.secret("S3 access key for backups", keys)
            answers["s3_secret_key"] = self.secret("S3 secret key for backups", keys)
        return answers

    def admin(self) -> dict[str, Any]:
        """Ask for the first instance admin; the password comes after the start."""
        self._console.say("\nFirst administrator")
        return {
            "email": self.text("Email address"),
            "name": self.text("Your name"),
            "organization": self.text("Name of the first organization"),
        }

    def all(self, *, with_admin: bool) -> InstallAnswers:
        """Ask every question and return valid answers."""
        while True:
            instance = self.instance()
            admin = self.section(self.admin, AdminAnswers) if with_admin else None
            storage = self.section(self.storage, StorageAnswers)
            folders = self.folders(admin.slug if admin else None)
            ai = self.section(self.ai, AiAnswers)
            ask_connectors = partial(self.connectors, str(instance["public_url"]))
            connectors = self.section(ask_connectors, ConnectorAnswers)
            workers = self.text(
                "\nFiles that one worker processes at the same time",
                self._defaults.get("worker_concurrency", 2),
            )
            backup = self.section(self.backup, BackupAnswers)
            try:
                return InstallAnswers.model_validate(
                    {
                        **instance,
                        "network": self._defaults.get("network") or {},
                        "storage": storage,
                        "local_folders": folders,
                        "ai": ai,
                        "connectors": connectors,
                        "worker_concurrency": workers,
                        "backup": backup,
                        "admin": admin,
                    }
                )
            except ValidationError as exc:
                for line in errors_of(exc):
                    self._console.say(f"  {line}")
                self._console.say("Please answer the questions again.")
