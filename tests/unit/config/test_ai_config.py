from typing import Any

import pytest
from pydantic import ValidationError

from framevory.ai.registry import AiTask, ProviderName
from framevory.config.schema import AiConfig

OPENAI = {"provider": "openai", "model": "vision-model", "secret_ref": "ai_key"}
OLLAMA = {"provider": "ollama", "model": "local-model", "base_url": "http://ollama:11434"}


def ai(mode: str, **tasks: Any) -> AiConfig:
    """Validate an AI section with the given mode and tasks."""
    return AiConfig.model_validate({"mode": mode, "tasks": tasks})


def test_local_mode_refuses_hosted_providers() -> None:
    """Local mode keeps data on servers that the operator runs."""
    with pytest.raises(ValidationError, match="not allowed in local mode"):
        ai("local", vision=OPENAI)


def test_disallowed_fallback_is_denied() -> None:
    """A fallback outside the mode is refused like a primary provider."""
    with pytest.raises(ValidationError, match="openai is not allowed in local mode"):
        ai("local", vision={**OLLAMA, "fallback": OPENAI})


def test_external_mode_refuses_self_hosted_providers() -> None:
    """External mode uses hosted providers only, so it needs no GPU."""
    with pytest.raises(ValidationError, match="not allowed in external mode"):
        ai("external", vision=OLLAMA)


def test_hybrid_mode_allows_both_kinds() -> None:
    """Hybrid mode accepts hosted and self-hosted providers with fallbacks."""
    config = ai("hybrid", vision={**OLLAMA, "fallback": OPENAI})
    settings = config.tasks.get(AiTask.VISION)
    assert settings is not None
    assert settings.fallback is not None
    assert settings.fallback.provider is ProviderName.OPENAI


def test_provider_must_support_the_task() -> None:
    """Anthropic has no embedding API."""
    embedding = {
        "provider": "anthropic",
        "model": "m",
        "secret_ref": "k",
        "profile": "text-v1",
        "dimensions": 1024,
    }
    with pytest.raises(ValidationError, match="does not support embedding"):
        ai("external", embedding=embedding)


@pytest.mark.parametrize(
    ("endpoint", "message"),
    [
        ({"provider": "gemini", "model": "m"}, "secret_ref is required"),
        ({"provider": "vllm", "model": "m"}, "base_url is required"),
    ],
)
def test_endpoints_need_keys_or_addresses(endpoint: dict[str, str], message: str) -> None:
    """Hosted providers need a key and self-hosted ones an address."""
    with pytest.raises(ValidationError, match=message):
        ai("hybrid", assistant=endpoint)


def test_embedding_fallback_must_keep_the_vector_space() -> None:
    """A fallback with another embedding model would mix vector spaces."""
    embedding = {
        **OLLAMA,
        "profile": "text-v1",
        "dimensions": 1024,
        "fallback": {**OLLAMA, "model": "other-model"},
    }
    with pytest.raises(ValidationError, match="same model"):
        ai("local", embedding=embedding)


def test_org_providers_stay_inside_the_mode() -> None:
    """Organizations cannot be allowed a provider that the instance mode forbids."""
    with pytest.raises(ValidationError, match="org provider openai"):
        AiConfig.model_validate({"mode": "local", "org_providers": ["openai"]})
