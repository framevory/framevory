import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass

import httpx

from framevory.ai.adapters import build_adapters
from framevory.ai.adapters.catalog import CATALOG_TIMEOUT_SECONDS, ModelCatalog
from framevory.ai.gateway import HEALTH_TEXT, check_vectors, probe
from framevory.ai.http import ProviderClient
from framevory.ai.ports import Endpoint, ModelInfo, ProviderAdapter
from framevory.ai.registry import PROVIDERS, AiTask, ProviderName
from framevory.common.errors import DomainError
from framevory.install.answers import InstallAnswers, ProviderAnswers
from framevory.install.files import InstallDir
from framevory.install.render import chosen_models
from framevory.storage.s3 import S3Location, open_bucket

CHECK_TIMEOUT_SECONDS = 30.0


@dataclass(frozen=True)
class CheckResult:
    """The outcome of one connection test; errors are codes, never secrets."""

    name: str
    ok: bool
    latency_ms: int
    error_code: str | None = None


def error_code(exc: Exception) -> str:
    """Return an error code that is safe to show."""
    return exc.code if isinstance(exc, DomainError) else "unavailable"


def _stored(value: str | None, folder: InstallDir, name: str) -> str | None:
    """Use a new value, else the stored secret."""
    return value or folder.read_secret(name)


async def check_storage(answers: InstallAnswers, folder: InstallDir) -> CheckResult | None:
    """Check an external bucket with its keys; the bundled store starts with the stack."""
    storage = answers.storage
    if storage.type != "s3" or storage.endpoint is None:
        return None
    access = storage.access_key.get_secret_value() if storage.access_key else None
    secret = storage.secret_key.get_secret_value() if storage.secret_key else None
    location = S3Location(
        endpoint=str(storage.endpoint).rstrip("/"),
        region=storage.region,
        bucket=storage.bucket,
        access_key=_stored(access, folder, "storage_access_key") or "",
        secret_key=_stored(secret, folder, "storage_secret_key") or "",
        path_style=storage.path_style,
    )
    started = time.monotonic()
    try:
        async with open_bucket(location) as bucket:
            await bucket.check()
    except Exception as exc:
        return CheckResult("storage", False, _elapsed(started), error_code(exc))
    return CheckResult("storage", True, _elapsed(started))


def _elapsed(started: float) -> int:
    """Return milliseconds since a start time."""
    return round((time.monotonic() - started) * 1000)


def endpoints(answers: InstallAnswers, folder: InstallDir) -> dict[AiTask, Endpoint]:
    """Resolve the endpoint of each chosen AI task, with the new or the stored key."""
    resolved: dict[AiTask, Endpoint] = {}
    for task, choice in chosen_models(answers.ai).items():
        info = PROVIDERS[choice.provider]
        key = _stored(choice.api_key, folder, choice.secret) if info.requires_key else None
        resolved[task] = Endpoint(
            provider=choice.provider,
            model=choice.model,
            base_url=choice.base_url or str(info.default_base_url),
            api_key=key,
            timeout_seconds=CHECK_TIMEOUT_SECONDS,
            dimensions=choice.dimensions,
        )
    return resolved


def provider_endpoint(
    answers: ProviderAnswers, folder: InstallDir, secret: str, model: str = ""
) -> Endpoint:
    """Resolve the endpoint of a provider before its models are chosen."""
    info = PROVIDERS[answers.provider]
    key = answers.api_key.get_secret_value() if answers.api_key else None
    return Endpoint(
        provider=answers.provider,
        model=model,
        base_url=str(answers.base_url or info.default_base_url).rstrip("/"),
        api_key=_stored(key, folder, secret) if info.requires_key else None,
        timeout_seconds=CATALOG_TIMEOUT_SECONDS,
    )


async def provider_models(endpoint: Endpoint, http: httpx.AsyncClient) -> list[ModelInfo]:
    """Return the models that a provider offers now, which also tests the key."""
    return await ModelCatalog(ProviderClient(http)).models(endpoint)


async def vector_size(endpoint: Endpoint, http: httpx.AsyncClient) -> int:
    """Return the size of the vectors that an embedding model makes."""
    result = await build_adapters(http)[endpoint.provider].embed(endpoint, [HEALTH_TEXT])
    check_vectors(result.vectors, 1, None)
    return len(result.vectors[0])


async def check_ai(
    answers: InstallAnswers,
    folder: InstallDir,
    adapters: Callable[
        [httpx.AsyncClient], Mapping[ProviderName, ProviderAdapter]
    ] = build_adapters,
) -> list[CheckResult]:
    """Send the smallest useful request to each chosen task, without retries."""
    results: list[CheckResult] = []
    async with httpx.AsyncClient(follow_redirects=False) as http:
        available = adapters(http)
        for task, endpoint in endpoints(answers, folder).items():
            started = time.monotonic()
            try:
                await probe(task, available[endpoint.provider], endpoint)
            except Exception as exc:
                results.append(CheckResult(f"ai.{task}", False, _elapsed(started), error_code(exc)))
            else:
                results.append(CheckResult(f"ai.{task}", True, _elapsed(started)))
    return results


async def check_connections(answers: InstallAnswers, folder: InstallDir) -> list[CheckResult]:
    """Test external storage and every chosen AI task before the configuration is written."""
    storage = await check_storage(answers, folder)
    return ([storage] if storage else []) + await check_ai(answers, folder)
