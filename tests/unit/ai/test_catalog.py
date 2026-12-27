from collections.abc import AsyncIterator
from typing import Any

import httpx
import pytest
import respx

from framevory.ai.adapters.catalog import ModelCatalog
from framevory.ai.errors import AiProviderError, AiUnavailableError
from framevory.ai.http import ProviderClient
from framevory.ai.ports import Endpoint, ModelInfo
from framevory.ai.registry import AiTask, ProviderName

BASE = "https://service.test/v1"


@pytest.fixture
async def catalog() -> AsyncIterator[ModelCatalog]:
    """Provide a catalog whose traffic respx intercepts."""
    async with httpx.AsyncClient() as http:
        yield ModelCatalog(ProviderClient(http))


def endpoint(provider: ProviderName) -> Endpoint:
    """Return an account at a fake provider."""
    return Endpoint(provider, "", BASE, api_key="secret-key")


def names(models: list[ModelInfo], task: AiTask) -> list[str]:
    """Return the models that fit a task."""
    return [model.id for model in models if model.fits(task)]


@respx.mock
async def test_openai_sorts_by_date_and_leaves_out_other_purposes(catalog: ModelCatalog) -> None:
    """The names tell which OpenAI models cannot chat; a new name always shows."""
    route = respx.get(f"{BASE}/models").respond(
        json={
            "data": [
                {"id": "gpt-old", "created": 1},
                {"id": "brand-new", "created": 5},
                {"id": "text-embedding-large", "created": 4},
                {"id": "whisper-1", "created": 3},
                {"id": "gpt-image", "created": 2},
            ]
        }
    )
    models = await catalog.models(endpoint(ProviderName.OPENAI))
    assert route.calls.last.request.headers["authorization"] == "Bearer secret-key"
    assert names(models, AiTask.VISION) == ["brand-new", "gpt-old"]
    assert names(models, AiTask.TRANSCRIPTION) == ["brand-new", "whisper-1", "gpt-old"]


@respx.mock
async def test_anthropic_reads_every_page_and_image_support(catalog: ModelCatalog) -> None:
    """A model without image input can still serve the assistant."""

    def reply(request: httpx.Request) -> httpx.Response:
        """Return the second page after the last model of the first one."""
        assert request.headers["x-api-key"] == "secret-key"
        if request.url.params.get("after_id") == "claude-a":
            item: dict[str, Any] = {
                "id": "claude-text",
                "capabilities": {"image_input": {"supported": False}},
            }
            return httpx.Response(200, json={"data": [item], "has_more": False})
        item = {"id": "claude-a", "display_name": "Claude A"}
        return httpx.Response(200, json={"data": [item], "has_more": True, "last_id": "claude-a"})

    respx.get(f"{BASE}/models").mock(side_effect=reply)
    models = await catalog.models(endpoint(ProviderName.ANTHROPIC))
    assert models[0].name == "Claude A"
    assert names(models, AiTask.VISION) == ["claude-a"]
    assert names(models, AiTask.ASSISTANT) == ["claude-a", "claude-text"]


@respx.mock
async def test_gemini_reads_every_page_and_the_methods(catalog: ModelCatalog) -> None:
    """The model names lose their prefix and the methods give the tasks."""

    def reply(request: httpx.Request) -> httpx.Response:
        """Return the second page for its token."""
        if request.url.params.get("pageToken") == "next":
            item = {"name": "models/embed", "supportedGenerationMethods": ["embedContent"]}
            return httpx.Response(200, json={"models": [item]})
        item = {"name": "models/chat", "supportedGenerationMethods": ["generateContent"]}
        return httpx.Response(200, json={"models": [item], "nextPageToken": "next"})

    respx.get(f"{BASE}/models").mock(side_effect=reply)
    models = await catalog.models(endpoint(ProviderName.GEMINI))
    assert names(models, AiTask.VISION) == ["chat"]
    assert names(models, AiTask.EMBEDDING) == ["embed"]


@respx.mock
async def test_ollama_asks_each_model_for_its_capabilities(catalog: ModelCatalog) -> None:
    """A model without details stays in the list."""
    respx.get(f"{BASE}/api/tags").respond(
        json={"models": [{"name": "eyes:8b"}, {"name": "text:4b"}, {"name": "unknown:1b"}]}
    )
    respx.post(f"{BASE}/api/show", json={"model": "eyes:8b"}).respond(
        json={"capabilities": ["completion", "vision"]}
    )
    respx.post(f"{BASE}/api/show", json={"model": "text:4b"}).respond(
        json={"capabilities": ["completion"]}
    )
    respx.post(f"{BASE}/api/show", json={"model": "unknown:1b"}).respond(404, json={"error": "no"})
    models = await catalog.models(endpoint(ProviderName.OLLAMA))
    assert names(models, AiTask.VISION) == ["eyes:8b", "unknown:1b"]


@respx.mock
async def test_openrouter_checks_the_key_before_the_public_list(catalog: ModelCatalog) -> None:
    """The model list is public, so a wrong key must fail on its own request."""
    key = respx.get(f"{BASE}/key").respond(401, json={"error": {"message": "No auth"}})
    listed = respx.get(f"{BASE}/models").respond(
        json={
            "data": [
                {
                    "id": "maker/eyes",
                    "name": "Maker: Eyes",
                    "architecture": {
                        "input_modalities": ["text", "image"],
                        "output_modalities": ["text"],
                    },
                },
                {
                    "id": "maker/text",
                    "architecture": {"input_modalities": ["text"], "output_modalities": ["text"]},
                },
            ]
        }
    )
    with pytest.raises(AiProviderError) as caught:
        await catalog.models(endpoint(ProviderName.OPENROUTER))
    assert caught.value.code == "ai_auth_failed"
    assert not listed.called
    key.respond(json={"data": {}})
    models = await catalog.models(endpoint(ProviderName.OPENROUTER))
    assert names(models, AiTask.VISION) == ["maker/eyes"]
    assert names(models, AiTask.ASSISTANT) == ["maker/eyes", "maker/text"]


@respx.mock
async def test_xai_uses_its_language_model_list(catalog: ModelCatalog) -> None:
    """The list of xAI language models reports the modalities."""
    item = {"id": "grok-new", "input_modalities": ["text", "image"], "output_modalities": ["text"]}
    respx.get(f"{BASE}/language-models").respond(json={"models": [item]})
    models = await catalog.models(endpoint(ProviderName.XAI))
    assert names(models, AiTask.VISION) == ["grok-new"]


@pytest.mark.parametrize("wrapped", [True, False])
@respx.mock
async def test_mistral_reports_capabilities(catalog: ModelCatalog, wrapped: bool) -> None:
    """The documentation shows an object and a bare list; both work."""
    data = [
        {"id": "eyes", "capabilities": {"completion_chat": True, "vision": True}},
        {"id": "text", "capabilities": {"completion_chat": True, "vision": False}},
        {"id": "embed", "capabilities": {"completion_chat": False, "embedding": True}},
    ]
    respx.get(f"{BASE}/models").mock(
        return_value=httpx.Response(200, json={"data": data} if wrapped else data)
    )
    models = await catalog.models(endpoint(ProviderName.MISTRAL))
    assert names(models, AiTask.VISION) == ["eyes"]
    assert names(models, AiTask.ASSISTANT) == ["eyes", "text"]


@respx.mock
async def test_other_services_show_every_model(catalog: ModelCatalog) -> None:
    """Without capabilities the admin decides; entries without an id are skipped."""
    respx.get(f"{BASE}/models").respond(json={"data": [{"id": "my-image-model"}, {"object": "x"}]})
    models = await catalog.models(endpoint(ProviderName.OTHER))
    assert models == [ModelInfo("my-image-model")]


@respx.mock
async def test_a_missing_list_and_a_dead_server_differ(catalog: ModelCatalog) -> None:
    """The caller can accept a service without a list but not one that is down."""
    route = respx.get(f"{BASE}/models").respond(404)
    with pytest.raises(AiProviderError) as caught:
        await catalog.models(endpoint(ProviderName.OTHER))
    assert caught.value.code == "ai_request_rejected"
    route.mock(side_effect=httpx.ConnectError("refused"))
    with pytest.raises(AiUnavailableError):
        await catalog.models(endpoint(ProviderName.OTHER))
