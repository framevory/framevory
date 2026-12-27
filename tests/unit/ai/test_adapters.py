import json
from collections.abc import AsyncIterator
from typing import Any

import httpx
import pytest
import respx

from framevory.ai.adapters import build_adapters
from framevory.ai.errors import (
    AiInputError,
    AiProviderError,
    AiUnavailableError,
    CapabilityUnsupportedError,
)
from framevory.ai.ports import (
    AudioInput,
    Endpoint,
    GenerateRequest,
    Message,
    Tool,
    ToolCall,
    VisionRequest,
)
from framevory.ai.registry import ProviderName

IMAGE = VisionRequest(b"\x89PNG-bytes", "image/png", "Describe in JSON.", "Return JSON.")
TOOL = Tool(
    "search_assets",
    "Search the library.",
    {"type": "object", "properties": {"query": {"type": "string"}}, "additionalProperties": False},
)
CONVERSATION = GenerateRequest(
    "You help.",
    [
        Message("user", "Find beach photos"),
        Message("assistant", "", (ToolCall("c1", "search_assets", {"query": "beach"}),)),
        Message("tool", "3 results", tool_call_id="c1", tool_name="search_assets"),
    ],
    [TOOL],
)


def endpoint(provider: ProviderName, base_url: str, **extra: Any) -> Endpoint:
    """Return an endpoint for a fake provider."""
    return Endpoint(provider, "test-model", base_url, api_key="secret-key", **extra)


def sent(route: respx.Route) -> dict[str, Any]:
    """Return the JSON body of the last request sent to a route."""
    body: dict[str, Any] = json.loads(route.calls.last.request.content)
    return body


@pytest.fixture
async def http() -> AsyncIterator[httpx.AsyncClient]:
    """Provide an HTTP client whose traffic respx intercepts."""
    async with httpx.AsyncClient() as client:
        yield client


@respx.mock
async def test_openai_vision_sends_a_data_url_and_reads_usage(http: httpx.AsyncClient) -> None:
    """OpenAI gets the image inline, JSON mode and the completion token limit."""
    route = respx.post("https://api.test/v1/chat/completions").respond(
        json={
            "model": "test-model-2026",
            "choices": [{"message": {"content": '{"description": "a beach"}'}}],
            "usage": {"prompt_tokens": 120, "completion_tokens": 30},
        }
    )
    adapter = build_adapters(http)[ProviderName.OPENAI]
    result = await adapter.describe_image(
        endpoint(ProviderName.OPENAI, "https://api.test/v1", max_output_tokens=500), IMAGE
    )
    body = sent(route)
    assert route.calls.last.request.headers["authorization"] == "Bearer secret-key"
    assert body["max_completion_tokens"] == 500
    assert body["response_format"] == {"type": "json_object"}
    assert body["messages"][1]["content"][1]["image_url"]["url"].startswith(
        "data:image/png;base64,"
    )
    assert result.text == '{"description": "a beach"}'
    assert (result.usage.input_tokens, result.usage.output_tokens) == (120, 30)
    assert result.usage.model_revision == "test-model-2026"


@respx.mock
async def test_vllm_uses_only_widely_supported_parameters(http: httpx.AsyncClient) -> None:
    """The compatible mode sends max_tokens and no JSON mode or dimensions."""
    chat = respx.post("http://vllm:8000/v1/chat/completions").respond(
        json={"choices": [{"message": {"content": "{}"}}]}
    )
    embed = respx.post("http://vllm:8000/v1/embeddings").respond(
        json={"data": [{"index": 0, "embedding": [0.1, 0.2]}]}
    )
    adapter = build_adapters(http)[ProviderName.VLLM]
    target = Endpoint(ProviderName.VLLM, "m", "http://vllm:8000/v1", dimensions=2)
    await adapter.describe_image(target, IMAGE)
    await adapter.embed(target, ["text"])
    assert "max_tokens" in sent(chat)
    assert "response_format" not in sent(chat)
    assert "dimensions" not in sent(embed)
    assert "authorization" not in chat.calls.last.request.headers


@pytest.mark.parametrize(
    ("provider", "limit", "json_mode"),
    [
        (ProviderName.XAI, "max_completion_tokens", False),
        (ProviderName.META, "max_completion_tokens", True),
        (ProviderName.MISTRAL, "max_tokens", True),
        (ProviderName.DEEPSEEK, "max_tokens", True),
        (ProviderName.OPENROUTER, "max_tokens", True),
        (ProviderName.OTHER, "max_tokens", False),
    ],
)
@respx.mock
async def test_each_service_gets_the_parameters_that_it_documents(
    http: httpx.AsyncClient, provider: ProviderName, limit: str, json_mode: bool
) -> None:
    """Services with the OpenAI API differ in the token limit and in JSON mode."""
    chat = respx.post("https://service.test/v1/chat/completions").respond(
        json={"choices": [{"message": {"content": "{}"}}]}
    )
    adapter = build_adapters(http)[provider]
    await adapter.describe_image(endpoint(provider, "https://service.test/v1"), IMAGE)
    limits = {"max_tokens", "max_completion_tokens"} & set(sent(chat))
    assert limits == {limit}
    assert ("response_format" in sent(chat)) is json_mode


@respx.mock
async def test_openai_embeddings_keep_input_order(http: httpx.AsyncClient) -> None:
    """Vectors come back sorted by index whatever the reply order."""
    route = respx.post("https://api.test/v1/embeddings").respond(
        json={
            "data": [{"index": 1, "embedding": [0.0, 1.0]}, {"index": 0, "embedding": [1, 0]}],
            "usage": {"prompt_tokens": 7},
        }
    )
    adapter = build_adapters(http)[ProviderName.OPENAI]
    result = await adapter.embed(
        endpoint(ProviderName.OPENAI, "https://api.test/v1", dimensions=2), ["a", "b"]
    )
    assert sent(route)["dimensions"] == 2
    assert result.vectors == [[1.0, 0.0], [0.0, 1.0]]
    assert result.usage.input_tokens == 7


@respx.mock
async def test_openai_transcription_returns_millisecond_segments(http: httpx.AsyncClient) -> None:
    """Verbose JSON segments become millisecond offsets."""
    route = respx.post("https://api.test/v1/audio/transcriptions").respond(
        json={
            "language": "english",
            "duration": 2.5,
            "segments": [{"start": 0.0, "end": 1.24, "text": " Hello "}],
        }
    )
    adapter = build_adapters(http)[ProviderName.OPENAI]
    result = await adapter.transcribe(
        endpoint(ProviderName.OPENAI, "https://api.test/v1"),
        AudioInput(b"RIFF", "audio/wav", language="en"),
    )
    form = route.calls.last.request.content
    assert b'name="response_format"\r\n\r\nverbose_json' in form
    assert b'name="language"\r\n\r\nen' in form
    assert result.segments[0].start_ms == 0
    assert result.segments[0].end_ms == 1240
    assert result.segments[0].text == "Hello"
    assert result.usage.audio_ms == 2500


@respx.mock
async def test_transcription_without_timestamps_is_rejected(http: httpx.AsyncClient) -> None:
    """A model that returns only text cannot feed timestamped search."""
    respx.post("https://api.test/v1/audio/transcriptions").respond(json={"text": "Hello"})
    adapter = build_adapters(http)[ProviderName.OPENAI]
    with pytest.raises(AiProviderError) as caught:
        await adapter.transcribe(
            endpoint(ProviderName.OPENAI, "https://api.test/v1"), AudioInput(b"x", "audio/wav")
        )
    assert caught.value.code == "ai_invalid_output"


@respx.mock
async def test_openai_tools_round_trip(http: httpx.AsyncClient) -> None:
    """Tool calls and tool results map to the chat completion format."""
    route = respx.post("https://api.test/v1/chat/completions").respond(
        json={
            "choices": [
                {
                    "message": {
                        "content": None,
                        "tool_calls": [
                            {
                                "id": "c2",
                                "type": "function",
                                "function": {
                                    "name": "search_assets",
                                    "arguments": '{"query": "sea"}',
                                },
                            }
                        ],
                    }
                }
            ]
        }
    )
    adapter = build_adapters(http)[ProviderName.OPENAI]
    result = await adapter.generate(
        endpoint(ProviderName.OPENAI, "https://api.test/v1"), CONVERSATION
    )
    messages = sent(route)["messages"]
    assert messages[2]["tool_calls"][0]["function"]["arguments"] == '{"query": "beach"}'
    assert messages[3] == {"role": "tool", "tool_call_id": "c1", "content": "3 results"}
    assert sent(route)["tools"][0]["function"]["name"] == "search_assets"
    assert result.tool_calls == [ToolCall("c2", "search_assets", {"query": "sea"})]


@pytest.mark.parametrize(
    ("status", "headers", "error", "code"),
    [
        (401, {}, AiProviderError, "ai_auth_failed"),
        (400, {}, AiProviderError, "ai_request_rejected"),
        (429, {"retry-after": "7"}, AiUnavailableError, "ai_rate_limited"),
        (503, {}, AiUnavailableError, "ai_unavailable"),
        (529, {}, AiUnavailableError, "ai_unavailable"),
    ],
)
async def test_provider_failures_map_to_stable_codes(
    http: httpx.AsyncClient,
    status: int,
    headers: dict[str, str],
    error: type[Exception],
    code: str,
) -> None:
    """Retryable failures and permanent refusals get different error types."""
    with respx.mock:
        respx.post("https://api.test/v1/embeddings").respond(
            status, json={"error": {"message": "provider says no"}}, headers=headers
        )
        adapter = build_adapters(http)[ProviderName.OPENAI]
        with pytest.raises(error) as caught:
            await adapter.embed(endpoint(ProviderName.OPENAI, "https://api.test/v1"), ["x"])
    assert getattr(caught.value, "code", None) == code
    assert "provider says no" in str(caught.value)
    if status == 429:
        assert isinstance(caught.value, AiUnavailableError)
        assert caught.value.retry_after == 7.0


@respx.mock
async def test_timeouts_are_retryable(http: httpx.AsyncClient) -> None:
    """A provider that does not answer in time gives ai_timeout."""
    respx.post("https://api.test/v1/embeddings").mock(side_effect=httpx.ReadTimeout("slow"))
    adapter = build_adapters(http)[ProviderName.OPENAI]
    with pytest.raises(AiUnavailableError) as caught:
        await adapter.embed(endpoint(ProviderName.OPENAI, "https://api.test/v1"), ["x"])
    assert caught.value.code == "ai_timeout"


@respx.mock
async def test_gemini_vision_and_embeddings(http: httpx.AsyncClient) -> None:
    """Gemini gets inline data, the key header and batch embedding requests."""
    base = "https://gemini.test/v1beta"
    chat = respx.post(f"{base}/models/test-model:generateContent").respond(
        json={
            "candidates": [{"content": {"parts": [{"text": '{"a":'}, {"text": "1}"}]}}],
            "usageMetadata": {"promptTokenCount": 50, "candidatesTokenCount": 5},
            "modelVersion": "test-model-001",
        }
    )
    embed = respx.post(f"{base}/models/test-model:batchEmbedContents").respond(
        json={"embeddings": [{"values": [0.5, 0.5]}, {"values": [1, 0]}]}
    )
    adapter = build_adapters(http)[ProviderName.GEMINI]
    target = endpoint(ProviderName.GEMINI, base)
    result = await adapter.describe_image(target, IMAGE)
    vectors = await adapter.embed(target, ["a", "b"])
    body = sent(chat)
    assert chat.calls.last.request.headers["x-goog-api-key"] == "secret-key"
    assert body["contents"][0]["parts"][1]["inlineData"]["mimeType"] == "image/png"
    assert body["generationConfig"]["responseMimeType"] == "application/json"
    assert result.text == '{"a":1}'
    assert result.usage.model_revision == "test-model-001"
    assert sent(embed)["requests"][1]["model"] == "models/test-model"
    assert vectors.vectors == [[0.5, 0.5], [1.0, 0.0]]


@respx.mock
async def test_gemini_function_calls_and_schema_cleanup(http: httpx.AsyncClient) -> None:
    """Function declarations drop unsupported keywords; calls come back as tool calls."""
    base = "https://gemini.test/v1beta"
    route = respx.post(f"{base}/models/test-model:generateContent").respond(
        json={
            "candidates": [
                {
                    "content": {
                        "parts": [
                            {"functionCall": {"name": "search_assets", "args": {"query": "x"}}}
                        ]
                    }
                }
            ]
        }
    )
    adapter = build_adapters(http)[ProviderName.GEMINI]
    result = await adapter.generate(endpoint(ProviderName.GEMINI, base), CONVERSATION)
    body = sent(route)
    parameters = body["tools"][0]["functionDeclarations"][0]["parameters"]
    assert "additionalProperties" not in parameters
    assert [content["role"] for content in body["contents"]] == ["user", "model", "user"]
    assert body["contents"][2]["parts"][0]["functionResponse"]["name"] == "search_assets"
    assert result.tool_calls[0].name == "search_assets"
    assert result.tool_calls[0].arguments == {"query": "x"}


@respx.mock
async def test_gemini_tool_round_returns_the_calls_as_sent(http: httpx.AsyncClient) -> None:
    """The signature and the call IDs go back unchanged, and parallel results share one turn."""
    base = "https://gemini.test/v1beta"
    parts = [
        {
            "functionCall": {"name": "search_assets", "args": {"query": "x"}, "id": "a1"},
            "thoughtSignature": "c2lnbmF0dXJl",
        },
        {"functionCall": {"name": "search_assets", "args": {"query": "y"}, "id": "a2"}},
        {"functionCall": {"name": "search_assets", "args": {"query": "z"}}},
    ]
    route = respx.post(f"{base}/models/test-model:generateContent").respond(
        json={"candidates": [{"content": {"parts": parts}}]}
    )
    adapter = build_adapters(http)[ProviderName.GEMINI]
    target = endpoint(ProviderName.GEMINI, base)
    question = Message("user", "Find x, y and z")
    first = await adapter.generate(target, GenerateRequest("s", [question], [TOOL]))
    assert "c2lnbmF0dXJl" not in repr(first)
    results = [
        Message("tool", f"result {call.arguments['query']}", (), call.id, call.name)
        for call in first.tool_calls
    ]
    turn = Message("assistant", first.text, tuple(first.tool_calls))
    await adapter.generate(target, GenerateRequest("s", [question, turn, *results], [TOOL]))
    asked, calls, answers = sent(route)["contents"]
    assert asked == {"role": "user", "parts": [{"text": "Find x, y and z"}]}
    assert calls == {"role": "model", "parts": parts}
    responses = [part["functionResponse"] for part in answers["parts"]]
    assert [response.get("id") for response in responses] == ["a1", "a2", None]
    assert [response["response"]["content"] for response in responses] == [
        "result x",
        "result y",
        "result z",
    ]


@respx.mock
async def test_gemini_blocked_prompt_is_a_refusal(http: httpx.AsyncClient) -> None:
    """A reply without candidates reports the block reason."""
    base = "https://gemini.test/v1beta"
    respx.post(f"{base}/models/test-model:generateContent").respond(
        json={"promptFeedback": {"blockReason": "SAFETY"}}
    )
    adapter = build_adapters(http)[ProviderName.GEMINI]
    with pytest.raises(AiProviderError, match="SAFETY") as caught:
        await adapter.describe_image(endpoint(ProviderName.GEMINI, base), IMAGE)
    assert caught.value.code == "ai_refused"


@respx.mock
async def test_anthropic_messages_and_tool_results(http: httpx.AsyncClient) -> None:
    """Anthropic gets the version header, image blocks and tool results as user turns."""
    base = "https://anthropic.test/v1"
    route = respx.post(f"{base}/messages").respond(
        json={
            "model": "test-model-x",
            "content": [
                {"type": "text", "text": "Searching."},
                {"type": "tool_use", "id": "t9", "name": "search_assets", "input": {"query": "y"}},
            ],
            "usage": {"input_tokens": 11, "output_tokens": 4},
        }
    )
    adapter = build_adapters(http)[ProviderName.ANTHROPIC]
    result = await adapter.generate(endpoint(ProviderName.ANTHROPIC, base), CONVERSATION)
    body = sent(route)
    headers = route.calls.last.request.headers
    assert headers["x-api-key"] == "secret-key"
    assert headers["anthropic-version"] == "2023-06-01"
    assert body["tools"][0]["input_schema"]["type"] == "object"
    assert body["messages"][2]["content"][0]["type"] == "tool_result"
    assert result.text == "Searching."
    assert result.tool_calls == [ToolCall("t9", "search_assets", {"query": "y"})]
    assert (result.usage.input_tokens, result.usage.output_tokens) == (11, 4)


async def test_anthropic_refuses_large_images_before_sending(http: httpx.AsyncClient) -> None:
    """Images over the provider limit fail without a request."""
    adapter = build_adapters(http)[ProviderName.ANTHROPIC]
    large = VisionRequest(b"x" * (5 * 1024 * 1024 + 1), "image/jpeg", "s", "p")
    with respx.mock(assert_all_called=False), pytest.raises(AiInputError):
        await adapter.describe_image(endpoint(ProviderName.ANTHROPIC, "https://a.test/v1"), large)


@respx.mock
async def test_ollama_chat_embed_and_tools(http: httpx.AsyncClient) -> None:
    """Ollama gets base64 images, JSON format and native embedding requests."""
    base = "http://ollama:11434"
    chat = respx.post(f"{base}/api/chat").respond(
        json={
            "model": "test-model",
            "message": {
                "content": "",
                "tool_calls": [
                    {"function": {"name": "search_assets", "arguments": {"query": "z"}}}
                ],
            },
            "prompt_eval_count": 9,
            "eval_count": 2,
        }
    )
    embed = respx.post(f"{base}/api/embed").respond(json={"embeddings": [[0.1, 0.9]]})
    adapter = build_adapters(http)[ProviderName.OLLAMA]
    target = Endpoint(ProviderName.OLLAMA, "test-model", base)
    result = await adapter.generate(target, CONVERSATION)
    vectors = await adapter.embed(target, ["a"])
    body = sent(chat)
    assert body["stream"] is False
    assert body["messages"][3] == {
        "role": "tool",
        "content": "3 results",
        "tool_name": "search_assets",
    }
    assert result.tool_calls[0].arguments == {"query": "z"}
    assert sent(embed) == {"model": "test-model", "input": ["a"]}
    assert vectors.vectors == [[0.1, 0.9]]


@pytest.mark.parametrize(
    ("provider", "method"),
    [
        (ProviderName.ANTHROPIC, "embed"),
        (ProviderName.ANTHROPIC, "transcribe"),
        (ProviderName.GEMINI, "transcribe"),
        (ProviderName.OLLAMA, "transcribe"),
    ],
)
async def test_unsupported_tasks_fail_clearly(
    http: httpx.AsyncClient, provider: ProviderName, method: str
) -> None:
    """Adapters never pretend to support a task their provider lacks."""
    adapter = build_adapters(http)[provider]
    target = endpoint(provider, "https://provider.test")
    argument: Any = ["x"] if method == "embed" else AudioInput(b"x", "audio/wav")
    with pytest.raises(CapabilityUnsupportedError):
        await getattr(adapter, method)(target, argument)
