from typing import Any

from framevory.install.files import InstallDir
from framevory.install.render import (
    AI_SEARCH_SECRET,
    AI_SECRET,
    BACKUP_S3_ACCESS,
    BACKUP_TARGET,
    BUNDLED_ENDPOINT,
    CONNECTOR_SECRETS,
    REPOSITORY_MOUNT,
)

STORED_SECRETS = (
    "storage_access_key",
    "storage_secret_key",
    AI_SECRET,
    AI_SEARCH_SECRET,
    BACKUP_TARGET,
    BACKUP_S3_ACCESS,
)


def _provider(tasks: list[dict[str, Any]], secret: str) -> dict[str, Any] | None:
    """Return the one provider of some tasks, or nothing when the questions cannot express it."""
    used = {(task.get("provider"), task.get("base_url")) for task in tasks}
    secrets = {task.get("secret_ref") for task in tasks} - {None, secret}
    if len(used) != 1 or secrets or any(task.get("fallback") for task in tasks):
        return None
    provider, base_url = used.pop()
    return {"provider": provider, **({"base_url": base_url} if base_url else {})}


def _ai(section: dict[str, Any]) -> dict[str, Any]:
    """Describe AI settings as answers: one provider, and a second one only for search."""
    tasks: dict[str, Any] = dict(section.get("tasks") or {})
    if not tasks:
        return {}
    custom = {"keep": True}
    if section.get("embedding_next"):
        return custom
    embedding = tasks.get("embedding")
    models: dict[str, Any] = {name: task["model"] for name, task in tasks.items()}
    same = _provider(list(tasks.values()), AI_SECRET)
    if same is not None:
        if embedding:
            models["embedding_dimensions"] = embedding.get("dimensions")
            models["embedding_profile"] = embedding.get("profile")
        return {**same, "models": models}
    if embedding is None:
        return custom
    main = _provider([task for name, task in tasks.items() if name != "embedding"], AI_SECRET)
    search = _provider([embedding], AI_SEARCH_SECRET)
    if main is None or search is None:
        return custom
    models.pop("embedding")
    details = {key: embedding.get(key) for key in ("model", "dimensions", "profile")}
    return {**main, "models": models, "search": {**search, **details}}


def _connectors(section: dict[str, Any]) -> dict[str, Any]:
    """Describe the provider apps as answers, without their secrets."""
    fields = ("client_id", "tenant")
    return {
        provider: {key: section[provider][key] for key in fields if key in section[provider]}
        for provider in CONNECTOR_SECRETS
        if section.get(provider)
    }


def _repository(folder: InstallDir, env: dict[str, str]) -> str | None:
    """Return the backup repository; remote addresses with credentials stay hidden."""
    target = folder.read_secret(BACKUP_TARGET)
    if target is None:
        return None
    if target == REPOSITORY_MOUNT:
        return env.get("FRAMEVORY_BACKUP_DIR")
    return None if "@" in target else target


def current_defaults(folder: InstallDir) -> dict[str, Any]:
    """Return the answers of an earlier install, without secret values."""
    raw = folder.read_config()
    if raw is None:
        return {}
    env = folder.read_env()
    instance = raw.get("instance") or {}
    storage = raw.get("storage") or {}
    managed = storage.get("managed") or {}
    bundled = managed.get("endpoint", BUNDLED_ENDPOINT).rstrip("/") == BUNDLED_ENDPOINT
    hosts = folder.read_media_folders()
    backup = raw.get("backup") or {}
    defaults: dict[str, Any] = {
        "instance_name": instance.get("name", "Framevory"),
        "public_url": instance.get("public_url"),
        "network": {
            "http_bind": env.get("FRAMEVORY_HTTP_BIND", "80"),
            "https_bind": env.get("FRAMEVORY_HTTPS_BIND", "443"),
        },
        "storage": {"type": "bundled", "bucket": managed.get("bucket", "framevory-media")}
        if bundled
        else {
            "type": "s3",
            "endpoint": managed.get("endpoint"),
            "region": managed.get("region", "us-east-1"),
            "bucket": managed.get("bucket"),
            "path_style": managed.get("path_style", True),
        },
        "local_folders": [
            {
                "id": root["id"],
                "name": root.get("display_name", root["id"]),
                "host_path": hosts[root["id"]],
                "organizations": list(root.get("organizations", [])),
            }
            for root in storage.get("local_roots") or []
            if root.get("id") in hosts
        ],
        "ai": _ai(raw.get("ai") or {}),
        "connectors": _connectors(raw.get("connectors") or {}),
        "worker_concurrency": int(env.get("FRAMEVORY_WORKER_CONCURRENCY", "2")),
        "backup": {
            "enabled": bool(backup.get("enabled", False)),
            "schedule": backup.get("schedule", "0 3 * * *"),
            "retention_days": backup.get("retention_days", 14),
            "repository": _repository(folder, env),
        },
    }
    site = env.get("FRAMEVORY_SITE_ADDRESS")
    url = str(defaults["public_url"] or "")
    derived = (
        url.split("://", 1)[-1].split("/", 1)[0].split(":")[0] if url.startswith("https") else ":80"
    )
    if site and site != derived:
        defaults["network"]["site_address"] = site
    return defaults


def stored_secrets(folder: InstallDir) -> dict[str, bool]:
    """Report which secrets the answers may leave empty to keep."""
    stored = {name: folder.has_secret(name) for name in STORED_SECRETS}
    apps = (folder.read_config() or {}).get("connectors") or {}
    for provider, name in CONNECTOR_SECRETS.items():
        reference = (apps.get(provider) or {}).get("client_secret_ref")
        stored[name] = reference is not None and (reference != name or folder.has_secret(name))
    return stored
