from dataclasses import dataclass
from enum import StrEnum


class AiMode(StrEnum):
    """Where AI inference may run."""

    EXTERNAL = "external"
    HYBRID = "hybrid"
    LOCAL = "local"


class ProviderName(StrEnum):
    """Supported AI provider adapters."""

    OPENAI = "openai"
    GEMINI = "gemini"
    ANTHROPIC = "anthropic"
    OLLAMA = "ollama"
    VLLM = "vllm"


class AiTask(StrEnum):
    """Work that Framevory asks an AI provider to do."""

    VISION = "vision"
    EMBEDDING = "embedding"
    ASSISTANT = "assistant"
    TRANSCRIPTION = "transcription"


ALL_TASKS = frozenset(AiTask)
COMMON_IMAGE_TYPES = frozenset({"image/jpeg", "image/png", "image/webp", "image/gif"})


@dataclass(frozen=True)
class ProviderInfo:
    """What an adapter can do; a deployed model may support less."""

    tasks: frozenset[AiTask]
    default_base_url: str | None
    requires_key: bool
    self_hosted: bool
    image_types: frozenset[str]


PROVIDERS: dict[ProviderName, ProviderInfo] = {
    ProviderName.OPENAI: ProviderInfo(
        ALL_TASKS, "https://api.openai.com/v1", True, False, COMMON_IMAGE_TYPES
    ),
    ProviderName.GEMINI: ProviderInfo(
        frozenset({AiTask.VISION, AiTask.EMBEDDING, AiTask.ASSISTANT}),
        "https://generativelanguage.googleapis.com/v1beta",
        True,
        False,
        frozenset({"image/jpeg", "image/png", "image/webp", "image/heic", "image/heif"}),
    ),
    ProviderName.ANTHROPIC: ProviderInfo(
        frozenset({AiTask.VISION, AiTask.ASSISTANT}),
        "https://api.anthropic.com/v1",
        True,
        False,
        COMMON_IMAGE_TYPES,
    ),
    ProviderName.OLLAMA: ProviderInfo(
        frozenset({AiTask.VISION, AiTask.EMBEDDING, AiTask.ASSISTANT}),
        None,
        False,
        True,
        frozenset({"image/jpeg", "image/png"}),
    ),
    ProviderName.VLLM: ProviderInfo(ALL_TASKS, None, False, True, COMMON_IMAGE_TYPES),
}


def provider_allowed(mode: AiMode, provider: ProviderName) -> bool:
    """Return whether the instance mode permits a provider: local keeps data on own servers."""
    self_hosted = PROVIDERS[provider].self_hosted
    if mode is AiMode.LOCAL:
        return self_hosted
    if mode is AiMode.EXTERNAL:
        return not self_hosted
    return True


def provider_supports(provider: ProviderName, task: AiTask) -> bool:
    """Return whether the adapter implements a task."""
    return task in PROVIDERS[provider].tasks
