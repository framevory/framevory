from collections.abc import Iterable
from typing import Any

from framevory.ai.adapters.anthropic import API_VERSION
from framevory.ai.adapters.base import as_dict, as_int, as_list, optional_dict, optional_str, url
from framevory.ai.errors import AiProviderError
from framevory.ai.http import ProviderClient
from framevory.ai.ports import Endpoint, ModelInfo
from framevory.ai.registry import CHAT_TASKS, AiTask, ProviderName

CATALOG_TIMEOUT_SECONDS = 20.0
PAGE_SIZE = "1000"
MAX_PAGES = 20
MAX_LOCAL_MODELS = 100
ASSISTANT_ONLY = frozenset({AiTask.ASSISTANT})
MISTRAL_CAPABILITIES = {
    "completion_chat": AiTask.ASSISTANT,
    "vision": AiTask.VISION,
    "embedding": AiTask.EMBEDDING,
    "audio_transcription": AiTask.TRANSCRIPTION,
}
OLLAMA_CAPABILITIES = {
    "completion": AiTask.ASSISTANT,
    "vision": AiTask.VISION,
    "embedding": AiTask.EMBEDDING,
}
OUTPUT_MODALITIES = {"embeddings": AiTask.EMBEDDING, "transcription": AiTask.TRANSCRIPTION}
NAMED_BY_PURPOSE = frozenset({ProviderName.OPENAI, ProviderName.META})
NAMES = {
    "embedding": AiTask.EMBEDDING,
    "whisper": AiTask.TRANSCRIPTION,
    "transcribe": AiTask.TRANSCRIPTION,
}
OTHER_PURPOSES = (
    "tts",
    "image",
    "dall-e",
    "video",
    "sora",
    "audio",
    "voice",
    "realtime",
    "moderation",
    "sam-",
)


class ModelCatalog:
    """The models that a provider offers now, read from its own API."""

    def __init__(self, client: ProviderClient) -> None:
        self._client = client

    async def models(self, endpoint: Endpoint) -> list[ModelInfo]:
        """Return the models of an endpoint, the newest first when the provider gives dates."""
        if endpoint.provider is ProviderName.ANTHROPIC:
            return await self._anthropic(endpoint)
        if endpoint.provider is ProviderName.GEMINI:
            return await self._gemini(endpoint)
        if endpoint.provider is ProviderName.OLLAMA:
            return await self._ollama(endpoint)
        return await self._openai(endpoint)

    async def _get(
        self,
        endpoint: Endpoint,
        path: str,
        headers: dict[str, str] | None = None,
        params: dict[str, str] | None = None,
    ) -> Any:
        """Read one address of the provider, by default with a bearer key."""
        if headers is None:
            key = endpoint.api_key
            headers = {"Authorization": f"Bearer {key}"} if key else {}
        return await self._client.get_json(
            url(endpoint, path),
            headers=headers,
            params=params,
            timeout_seconds=endpoint.timeout_seconds,
        )

    async def _anthropic(self, endpoint: Endpoint) -> list[ModelInfo]:
        """Read every page; image input is a capability of each model."""
        headers = {"x-api-key": endpoint.api_key or "", "anthropic-version": API_VERSION}
        params = {"limit": PAGE_SIZE}
        models: list[ModelInfo] = []
        for _ in range(MAX_PAGES):
            page = as_dict(await self._get(endpoint, "/models", headers, params), "model list")
            for item in _items(page.get("data")):
                images = optional_dict(optional_dict(item.get("capabilities")).get("image_input"))
                tasks = ASSISTANT_ONLY if images.get("supported") is False else CHAT_TASKS
                models.append(ModelInfo(item["id"], optional_str(item.get("display_name")), tasks))
            last = page.get("last_id")
            if page.get("has_more") is not True or not isinstance(last, str):
                break
            params = {**params, "after_id": last}
        return models

    async def _gemini(self, endpoint: Endpoint) -> list[ModelInfo]:
        """Read every page; the API does not say which models accept images."""
        headers = {"x-goog-api-key": endpoint.api_key or ""}
        params = {"pageSize": PAGE_SIZE}
        models: list[ModelInfo] = []
        for _ in range(MAX_PAGES):
            page = as_dict(await self._get(endpoint, "/models", headers, params), "model list")
            for item in _items(page.get("models"), key="name"):
                methods = item.get("supportedGenerationMethods")
                known = methods if isinstance(methods, list) else []
                tasks = CHAT_TASKS if "generateContent" in known else frozenset[AiTask]()
                if "embedContent" in known:
                    tasks |= {AiTask.EMBEDDING}
                name = item["name"].removeprefix("models/")
                models.append(ModelInfo(name, optional_str(item.get("displayName")), tasks))
            token = page.get("nextPageToken")
            if not isinstance(token, str) or not token:
                break
            params = {**params, "pageToken": token}
        return models

    async def _ollama(self, endpoint: Endpoint) -> list[ModelInfo]:
        """List the models on the server and ask for the capabilities of each one."""
        reply = as_dict(await self._get(endpoint, "/api/tags"), "model list")
        names = [item["name"] for item in _items(reply.get("models"), key="name")]
        return [await self._ollama_model(endpoint, name) for name in names[:MAX_LOCAL_MODELS]]

    async def _ollama_model(self, endpoint: Endpoint, name: str) -> ModelInfo:
        """Describe one model; a model without details stays in the list."""
        try:
            details = await self._client.post_json(
                url(endpoint, "/api/show"),
                {"model": name},
                headers={"Authorization": f"Bearer {endpoint.api_key}"} if endpoint.api_key else {},
                timeout_seconds=endpoint.timeout_seconds,
            )
        except AiProviderError:
            return ModelInfo(name)
        known = details.get("capabilities")
        if not isinstance(known, list):
            return ModelInfo(name)
        return ModelInfo(
            name, None, frozenset(OLLAMA_CAPABILITIES[c] for c in known if c in OLLAMA_CAPABILITIES)
        )

    async def _openai(self, endpoint: Endpoint) -> list[ModelInfo]:
        """Read the list of a service with the OpenAI API and the capabilities it reports."""
        if endpoint.provider is ProviderName.OPENROUTER:
            await self._get(endpoint, "/key")  # the public model list does not check the key
        path = "/language-models" if endpoint.provider is ProviderName.XAI else "/models"
        reply = await self._get(endpoint, path)
        listed = reply if isinstance(reply, list) else optional_dict(reply)
        if isinstance(listed, dict):
            listed = listed.get("data", listed.get("models"))
        items = sorted(_items(listed), key=lambda item: -as_int(item.get("created")))
        return [
            ModelInfo(item["id"], optional_str(item.get("name")), _tasks(endpoint.provider, item))
            for item in items
        ]


def _items(value: Any, key: str = "id") -> Iterable[dict[str, Any]]:
    """Return the entries of a model list that have an identifier."""
    entries = [as_dict(item, "model list") for item in as_list(value, "model list")]
    return [entry for entry in entries if isinstance(entry.get(key), str) and entry[key]]


def _tasks(provider: ProviderName, item: dict[str, Any]) -> frozenset[AiTask] | None:
    """Return what a model can do from its capabilities, its modalities or its name."""
    capabilities = optional_dict(item.get("capabilities"))
    if "completion_chat" in capabilities:
        return frozenset(
            task for name, task in MISTRAL_CAPABILITIES.items() if capabilities.get(name) is True
        )
    details = optional_dict(item.get("architecture")) or item
    inputs, outputs = details.get("input_modalities"), details.get("output_modalities")
    if isinstance(inputs, list) and isinstance(outputs, list):
        tasks = {task for name, task in OUTPUT_MODALITIES.items() if name in outputs}
        if "text" in outputs:
            tasks |= CHAT_TASKS if "image" in inputs else ASSISTANT_ONLY
        return frozenset(tasks)
    return _tasks_of_name(item["id"]) if provider in NAMED_BY_PURPOSE else None


def _tasks_of_name(name: str) -> frozenset[AiTask] | None:
    """Sort out models whose name states a purpose; the others are unknown."""
    for part, task in NAMES.items():
        if part in name:
            return frozenset({task})
    return frozenset() if any(part in name for part in OTHER_PURPOSES) else None
