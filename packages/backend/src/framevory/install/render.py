import copy
import json
from collections.abc import Collection
from dataclasses import dataclass, field
from typing import Any

import yaml

from framevory.ai.registry import (
    PROVIDERS,
    AiMode,
    AiTask,
    ProviderName,
    provider_allowed,
)
from framevory.config.loader import ConfigError, parse_config
from framevory.config.schema import FramevoryConfig
from framevory.install.answers import (
    MODEL_TASKS,
    AiAnswers,
    InstallAnswers,
    SearchAnswers,
    slug_of,
)
from framevory.install.files import (
    GENERATED_SECRETS,
    OPTIONAL_SECRETS,
    InstallDir,
    format_env,
    random_secret,
    write_atomic,
)

BUNDLED_ENDPOINT = "http://rustfs:9000"
AI_SECRET = "ai_default"
AI_SEARCH_SECRET = "ai_search"
CONNECTOR_SECRETS = {
    "google_drive": "google_drive_client_secret",
    "microsoft": "microsoft_client_secret",
}
BACKUP_TARGET = "backup_target"
BACKUP_PASSWORD = "backup_password"
BACKUP_S3_ACCESS = "backup_s3_access_key"
BACKUP_S3_SECRET = "backup_s3_secret_key"
REPOSITORY_MOUNT = "/repository"
DEFAULT_BACKUP_DIR = "./backup/repository"
KEPT_ON_SAME_MODEL = (
    "timeout_seconds",
    "max_retries",
    "requests_per_minute",
    "max_input_bytes",
    "max_output_tokens",
    "pricing",
    "fallback",
)
MEDIA_SERVICES = ("api", "worker")


class InstallError(ValueError):
    """Raised when answers cannot become a valid installation."""


@dataclass(frozen=True)
class Rendered:
    """Files and secrets that one set of answers produces."""

    config: FramevoryConfig
    config_text: str
    env: dict[str, str]
    media_compose: str | None
    secrets: dict[str, str] = field(repr=False)
    generated: dict[str, str] = field(repr=False)
    notes: tuple[str, ...] = ()


@dataclass(frozen=True)
class ChosenModel:
    """The provider and the model that serve one AI task."""

    provider: ProviderName
    source: AiAnswers | SearchAnswers
    model: str
    secret: str = AI_SECRET
    dimensions: int | None = None
    profile: str | None = None

    @property
    def base_url(self) -> str | None:
        """Return the entered address, or none for the fixed one of the provider."""
        return str(self.source.base_url).rstrip("/") if self.source.base_url else None

    @property
    def api_key(self) -> str | None:
        """Return the entered key."""
        return self.source.api_key.get_secret_value() if self.source.api_key else None


def chosen_models(ai: AiAnswers) -> dict[AiTask, ChosenModel]:
    """Return what serves each AI task; search by meaning can have its own provider."""
    if ai.provider is None:
        return {}
    chosen: dict[AiTask, ChosenModel] = {}
    for task in MODEL_TASKS:
        model = ai.models.of(task)
        if task is AiTask.EMBEDDING and ai.search is not None:
            search = ai.search
            chosen[task] = ChosenModel(
                search.provider,
                search,
                search.model,
                AI_SEARCH_SECRET,
                search.dimensions,
                search.profile,
            )
        elif task is AiTask.EMBEDDING and model:
            size, profile = ai.models.embedding_dimensions, ai.models.embedding_profile
            chosen[task] = ChosenModel(ai.provider, ai, model, AI_SECRET, size, profile)
        elif model:
            chosen[task] = ChosenModel(ai.provider, ai, model)
    return chosen


def embedding_profile(provider: ProviderName, model: str, dimensions: int) -> str:
    """Name the vector profile after what makes vectors comparable."""
    return slug_of(f"{provider}-{model}-{dimensions}")


def _mode(providers: Collection[ProviderName], current: str | None) -> str:
    """Keep the current AI mode when it allows the providers, else pick the matching one."""
    order = (AiMode.EXTERNAL, AiMode.LOCAL, AiMode.HYBRID)
    allowed = [mode for mode in order if all(provider_allowed(mode, name) for name in providers)]
    return str(current) if current in allowed else str(allowed[0])


def _task(chosen: ChosenModel, previous: dict[str, Any]) -> dict[str, Any]:
    """Build one AI task and keep its limits when provider and model stay the same."""
    provider, model = chosen.provider, chosen.model
    same = previous.get("provider") == provider and previous.get("model") == model
    entry = {key: previous[key] for key in KEPT_ON_SAME_MODEL if same and key in previous}
    entry.update(provider=str(provider), model=model)
    if chosen.base_url is not None:
        entry["base_url"] = chosen.base_url
    if PROVIDERS[provider].requires_key:
        entry["secret_ref"] = chosen.secret
    if chosen.dimensions is not None:
        entry["dimensions"] = chosen.dimensions
        entry["profile"] = chosen.profile or embedding_profile(provider, model, chosen.dimensions)
    return entry


def _ai(answers: InstallAnswers, current: dict[str, Any], notes: list[str]) -> dict[str, Any]:
    """Build the AI section; a new embedding model next to stored vectors becomes a candidate."""
    if answers.ai.keep:
        if not current:
            raise InstallError("there are no current AI settings to keep")
        return current
    kept = {key: value for key, value in current.items() if key not in ("tasks", "embedding_next")}
    chosen = chosen_models(answers.ai)
    if not chosen:
        return {**kept, "mode": str(current.get("mode", AiMode.EXTERNAL)), "tasks": {}}
    previous_tasks: dict[str, Any] = current.get("tasks") or {}
    tasks = {
        task.value: _task(choice, previous_tasks.get(task.value) or {})
        for task, choice in chosen.items()
    }
    mode = _mode({choice.provider for choice in chosen.values()}, current.get("mode"))
    section = {**kept, "mode": mode, "tasks": tasks}
    old, new = previous_tasks.get("embedding"), tasks.get("embedding")
    if old and new and old.get("profile") != new["profile"]:
        tasks["embedding"] = old
        section["embedding_next"] = new
        notes.append(
            "The new embedding model is a candidate profile. Fill it with "
            "'framevory-admin search backfill' and switch with 'framevory-admin search activate'."
        )
    elif current.get("embedding_next") and new:
        section["embedding_next"] = current["embedding_next"]
    return section


def _storage(answers: InstallAnswers, current: dict[str, Any]) -> dict[str, Any]:
    """Build managed storage and the read-only local folders."""
    storage = answers.storage
    managed = dict(current.get("managed") or {})
    managed.update(
        type="s3",
        bucket=storage.bucket,
        access_key_ref="storage_access_key",
        secret_key_ref="storage_secret_key",
    )
    if storage.type == "bundled" or storage.endpoint is None:
        managed.update(endpoint=BUNDLED_ENDPOINT, region="us-east-1", path_style=True)
    else:
        managed.update(
            endpoint=str(storage.endpoint).rstrip("/"),
            region=storage.region,
            path_style=storage.path_style,
        )
    roots = [
        {
            "id": folder.id,
            "display_name": folder.name,
            "path": f"/media/{folder.id}",
            "organizations": list(folder.organizations),
        }
        for folder in answers.local_folders
    ]
    return {**current, "managed": managed, "local_roots": roots}


def _connectors(answers: InstallAnswers, current: dict[str, Any]) -> dict[str, Any]:
    """Build the provider apps and keep the addresses and the secret name of an earlier app."""
    if answers.connectors is None:
        return current
    section = {key: value for key, value in current.items() if key not in CONNECTOR_SECRETS}
    for provider, secret in CONNECTOR_SECRETS.items():
        app = getattr(answers.connectors, provider)
        if app is None:
            continue
        entry = {**(current.get(provider) or {}), **app.model_dump(exclude={"client_secret"})}
        if app.client_secret is not None or "client_secret_ref" not in entry:
            entry["client_secret_ref"] = secret
        section[provider] = entry
    return section


def _backup(answers: InstallAnswers, current: dict[str, Any]) -> dict[str, Any]:
    """Build the backup section; repository and password stay in secrets."""
    backup = answers.backup
    section = {
        **current,
        "enabled": backup.enabled,
        "schedule": backup.schedule,
        "retention_days": backup.retention_days,
    }
    if backup.enabled or backup.repository is not None:
        section["destination_ref"] = BACKUP_TARGET
        section["password_ref"] = BACKUP_PASSWORD
    if backup.repository is None:
        return section
    if backup.repository.startswith("s3:"):
        section.update(s3_access_key_ref=BACKUP_S3_ACCESS, s3_secret_key_ref=BACKUP_S3_SECRET)
    else:
        section.pop("s3_access_key_ref", None)
        section.pop("s3_secret_key_ref", None)
    return section


def render_config(
    answers: InstallAnswers, current: dict[str, Any] | None
) -> tuple[FramevoryConfig, dict[str, Any], tuple[str, ...]]:
    """Merge answers into the current configuration and validate the result."""
    raw = copy.deepcopy(current) if current else {}
    notes: list[str] = []
    raw["schema_version"] = 1
    instance = dict(raw.get("instance") or {})
    instance.update(name=answers.instance_name, public_url=str(answers.public_url).rstrip("/"))
    raw["instance"] = instance
    raw["storage"] = _storage(answers, dict(raw.get("storage") or {}))
    raw["ai"] = _ai(answers, dict(raw.get("ai") or {}), notes)
    connectors = _connectors(answers, dict(raw.pop("connectors", None) or {}))
    if connectors:
        raw["connectors"] = connectors
    raw["backup"] = _backup(answers, dict(raw.get("backup") or {}))
    raw = json.loads(json.dumps(raw))
    try:
        config = parse_config(raw)
    except ConfigError as exc:
        raise InstallError(str(exc)) from exc
    return config, raw, tuple(notes)


def render_env(answers: InstallAnswers, current: dict[str, str]) -> dict[str, str]:
    """Build the Compose settings and keep settings that the installer does not manage."""
    backup = answers.backup
    backup_dir = backup.repository if backup.is_folder and backup.repository else None
    return {
        **current,
        "COMPOSE_PROFILES": "bundled-storage" if answers.storage.type == "bundled" else "",
        "FRAMEVORY_CONFIG_FILE": "./framevory.yaml",
        "FRAMEVORY_SECRETS_DIR": "./secrets",
        "FRAMEVORY_SITE_ADDRESS": answers.site_address,
        "FRAMEVORY_HTTP_BIND": answers.network.http_bind,
        "FRAMEVORY_HTTPS_BIND": answers.network.https_bind,
        "FRAMEVORY_WORKER_CONCURRENCY": str(answers.worker_concurrency),
        "FRAMEVORY_BACKUP_DIR": backup_dir
        or current.get("FRAMEVORY_BACKUP_DIR", DEFAULT_BACKUP_DIR),
    }


def _extra_secrets(config: FramevoryConfig) -> list[str]:
    """Return the secrets that only some installations have: provider apps and AI for search."""
    apps = (config.connectors.google_drive, config.connectors.microsoft)
    used = {app.client_secret_ref for app in apps if app is not None}
    if any(item.secret_ref == AI_SEARCH_SECRET for item in config.ai.embedding_profiles()):
        used.add(AI_SEARCH_SECRET)
    return sorted(used & {*CONNECTOR_SECRETS.values(), AI_SEARCH_SECRET})


def render_media_compose(answers: InstallAnswers, config: FramevoryConfig) -> str | None:
    """Give the API and the worker the local folders, read-only, and the extra secrets."""
    secrets = _extra_secrets(config)
    if not answers.local_folders and not secrets:
        return None
    volumes = [
        {
            "type": "bind",
            "source": folder.host_path,
            "target": f"/media/{folder.id}",
            "read_only": True,
        }
        for folder in answers.local_folders
    ]
    service: dict[str, Any] = {}
    document: dict[str, Any] = {}
    if volumes:
        service["volumes"] = volumes
    if secrets:
        service["secrets"] = secrets
        document["secrets"] = {
            name: {"file": f"${{FRAMEVORY_SECRETS_DIR:-./secrets}}/{name}"} for name in secrets
        }
    document["services"] = {name: copy.deepcopy(service) for name in MEDIA_SERVICES}
    header = "# Written by the Framevory installer; run the installer again to change it.\n"
    return header + yaml.safe_dump(document, sort_keys=False)


def _required(name: str, value: str | None, folder: InstallDir, reason: str) -> dict[str, str]:
    """Return a new secret value, or nothing when one is stored; refuse when both are missing."""
    if value:
        return {name: value}
    if folder.has_secret(name):
        return {}
    raise InstallError(f"{reason} is required")


def _app_secrets(answers: InstallAnswers, folder: InstallDir) -> dict[str, str]:
    """Return the new secrets of provider apps; another secret name stays with the operator."""
    given: dict[str, str] = {}
    current = (folder.read_config() or {}).get("connectors") or {}
    for provider, name in CONNECTOR_SECRETS.items():
        app = getattr(answers.connectors, provider, None)
        if app is None:
            continue
        secret = app.client_secret.get_secret_value() if app.client_secret else None
        stored = (current.get(provider) or {}).get("client_secret_ref", name)
        if secret or stored == name:
            reason = f"connectors.{provider}.client_secret"
            given |= _required(name, secret, folder, reason)
    return given


def render_secrets(
    answers: InstallAnswers, folder: InstallDir
) -> tuple[dict[str, str], dict[str, str]]:
    """Return secrets from the answers and secrets to generate when missing."""
    given: dict[str, str] = {}
    generated = {name: random_secret() for name in GENERATED_SECRETS}
    storage = answers.storage
    if storage.type == "bundled":
        generated["storage_access_key"] = f"framevory{random_secret(8)}"
        generated["storage_secret_key"] = random_secret()
    else:
        access = storage.access_key.get_secret_value() if storage.access_key else None
        secret = storage.secret_key.get_secret_value() if storage.secret_key else None
        given |= _required("storage_access_key", access, folder, "storage.access_key")
        given |= _required("storage_secret_key", secret, folder, "storage.secret_key")
    for choice in chosen_models(answers.ai).values():
        if PROVIDERS[choice.provider].requires_key:
            reason = "ai.search.api_key" if choice.secret == AI_SEARCH_SECRET else "ai.api_key"
            given |= _required(choice.secret, choice.api_key, folder, reason)
    given |= _app_secrets(answers, folder)
    backup = answers.backup
    if backup.repository is not None:
        given[BACKUP_TARGET] = REPOSITORY_MOUNT if backup.is_folder else backup.repository
    elif backup.enabled and not folder.has_secret(BACKUP_TARGET):
        raise InstallError("backup.repository is required when backups are enabled")
    if backup.enabled or backup.repository is not None:
        generated[BACKUP_PASSWORD] = random_secret()
    if backup.repository and backup.repository.startswith("s3:"):
        access = backup.s3_access_key.get_secret_value() if backup.s3_access_key else None
        secret = backup.s3_secret_key.get_secret_value() if backup.s3_secret_key else None
        given |= _required(BACKUP_S3_ACCESS, access, folder, "backup.s3_access_key")
        given |= _required(BACKUP_S3_SECRET, secret, folder, "backup.s3_secret_key")
    return given, generated


def render(answers: InstallAnswers, folder: InstallDir) -> Rendered:
    """Turn answers and an earlier install into the files to write."""
    config, raw, notes = render_config(answers, folder.read_config())
    given, generated = render_secrets(answers, folder)
    header = "# Framevory configuration. See docs/configuration.md.\n"
    return Rendered(
        config=config,
        config_text=header + yaml.safe_dump(raw, sort_keys=False, allow_unicode=True),
        env=render_env(answers, folder.read_env()),
        media_compose=render_media_compose(answers, config),
        secrets=given,
        generated=generated,
        notes=notes,
    )


def apply(rendered: Rendered, folder: InstallDir) -> list[str]:
    """Write secrets first, then Compose settings and the configuration; return new secret names."""
    folder.prepare_secrets()
    created = [
        name for name, value in rendered.generated.items() if folder.ensure_secret(name, value)
    ]
    for name, value in rendered.secrets.items():
        folder.write_secret(name, value)
    for name in OPTIONAL_SECRETS:
        folder.ensure_placeholder(name)
    write_atomic(folder.env_path, format_env(rendered.env), 0o600)
    if rendered.media_compose is None:
        folder.media_compose_path.unlink(missing_ok=True)
    else:
        write_atomic(folder.media_compose_path, rendered.media_compose, 0o644)
    write_atomic(folder.config_path, rendered.config_text, 0o644)
    return sorted(created)
