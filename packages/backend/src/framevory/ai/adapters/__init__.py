import httpx

from framevory.ai.adapters.anthropic import AnthropicAdapter
from framevory.ai.adapters.gemini import GeminiAdapter
from framevory.ai.adapters.ollama import OllamaAdapter
from framevory.ai.adapters.openai import Dialect, OpenAiAdapter
from framevory.ai.http import ProviderClient
from framevory.ai.ports import ProviderAdapter
from framevory.ai.registry import ProviderName

COMPATIBLE = {
    ProviderName.VLLM: Dialect("vllm"),
    ProviderName.XAI: Dialect("xai", "max_completion_tokens"),
    ProviderName.META: Dialect("meta", "max_completion_tokens", json_mode=True),
    ProviderName.MISTRAL: Dialect("mistral", json_mode=True),
    ProviderName.DEEPSEEK: Dialect("deepseek", json_mode=True),
    ProviderName.OPENROUTER: Dialect("openrouter", json_mode=True, dimensions=True),
    ProviderName.OTHER: Dialect("other"),
}


def build_adapters(http: httpx.AsyncClient) -> dict[ProviderName, ProviderAdapter]:
    """Create one adapter per supported provider, sharing an HTTP client."""
    client = ProviderClient(http)
    return {
        ProviderName.OPENAI: OpenAiAdapter(client),
        ProviderName.GEMINI: GeminiAdapter(client),
        ProviderName.ANTHROPIC: AnthropicAdapter(client),
        ProviderName.OLLAMA: OllamaAdapter(client),
        **{name: OpenAiAdapter(client, dialect) for name, dialect in COMPATIBLE.items()},
    }
