import httpx

from framevory.ai.adapters.anthropic import AnthropicAdapter
from framevory.ai.adapters.gemini import GeminiAdapter
from framevory.ai.adapters.ollama import OllamaAdapter
from framevory.ai.adapters.openai import OpenAiAdapter
from framevory.ai.http import ProviderClient
from framevory.ai.ports import ProviderAdapter
from framevory.ai.registry import ProviderName


def build_adapters(http: httpx.AsyncClient) -> dict[ProviderName, ProviderAdapter]:
    """Create one adapter per supported provider, sharing an HTTP client."""
    client = ProviderClient(http)
    return {
        ProviderName.OPENAI: OpenAiAdapter(client),
        ProviderName.GEMINI: GeminiAdapter(client),
        ProviderName.ANTHROPIC: AnthropicAdapter(client),
        ProviderName.OLLAMA: OllamaAdapter(client),
        ProviderName.VLLM: OpenAiAdapter(client, compatible=True),
    }
