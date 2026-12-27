import json
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from framevory.ai.adapters.base import (
    BaseAdapter,
    as_dict,
    as_int,
    as_list,
    as_vector,
    b64,
    invalid_output,
    optional_dict,
    optional_str,
    parse_arguments,
    url,
)
from framevory.ai.http import ProviderClient
from framevory.ai.ports import (
    AudioInput,
    Completion,
    Embeddings,
    Endpoint,
    GenerateRequest,
    Generation,
    Message,
    ToolCall,
    Transcript,
    TranscriptSegment,
    Usage,
    VisionRequest,
)

MS_PER_SECOND = 1000


@dataclass(frozen=True)
class Dialect:
    """Which parameters a service with the OpenAI API accepts."""

    name: str
    token_limit: str = "max_tokens"
    json_mode: bool = False
    dimensions: bool = False


OPENAI = Dialect("openai", "max_completion_tokens", json_mode=True, dimensions=True)


class OpenAiAdapter(BaseAdapter):
    """OpenAI API, and every service that offers the same API in its own dialect."""

    def __init__(self, client: ProviderClient, dialect: Dialect = OPENAI) -> None:
        super().__init__(client)
        self._dialect = dialect
        self.name = dialect.name

    def _headers(self, endpoint: Endpoint) -> dict[str, str]:
        """Return the bearer authorization header when a key is set."""
        return {"Authorization": f"Bearer {endpoint.api_key}"} if endpoint.api_key else {}

    def _chat_body(
        self, endpoint: Endpoint, messages: list[dict[str, Any]], *, json_output: bool
    ) -> dict[str, Any]:
        """Build a chat completion request."""
        body: dict[str, Any] = {
            "model": endpoint.model,
            "messages": messages,
            self._dialect.token_limit: endpoint.max_output_tokens,
        }
        if json_output and self._dialect.json_mode:
            body["response_format"] = {"type": "json_object"}
        return body

    async def _chat(self, endpoint: Endpoint, body: dict[str, Any]) -> tuple[dict[str, Any], Usage]:
        """Send a chat completion and return the first message and the usage."""
        reply = await self._client.post_json(
            url(endpoint, "/chat/completions"),
            body,
            headers=self._headers(endpoint),
            timeout_seconds=endpoint.timeout_seconds,
        )
        choices = as_list(reply.get("choices"), "choices")
        if not choices:
            raise invalid_output("choices")
        message = as_dict(as_dict(choices[0], "choice").get("message"), "message")
        usage = optional_dict(reply.get("usage"))
        model = reply.get("model")
        return message, Usage(
            input_tokens=as_int(usage.get("prompt_tokens")),
            output_tokens=as_int(usage.get("completion_tokens")),
            model_revision=optional_str(model),
        )

    async def describe_image(self, endpoint: Endpoint, request: VisionRequest) -> Completion:
        """Send the image as a data URL with the instructions."""
        content = [
            {"type": "text", "text": request.prompt},
            {
                "type": "image_url",
                "image_url": {"url": f"data:{request.media_type};base64,{b64(request.image)}"},
            },
        ]
        messages: list[dict[str, Any]] = [
            {"role": "system", "content": request.system},
            {"role": "user", "content": content},
        ]
        message, usage = await self._chat(
            endpoint, self._chat_body(endpoint, messages, json_output=True)
        )
        text = message.get("content")
        if not isinstance(text, str):
            raise invalid_output("text")
        return Completion(text, usage)

    async def embed(self, endpoint: Endpoint, texts: Sequence[str]) -> Embeddings:
        """Embed all texts in one request and keep the input order."""
        body: dict[str, Any] = {
            "model": endpoint.model,
            "input": list(texts),
            "encoding_format": "float",
        }
        if endpoint.dimensions and self._dialect.dimensions:
            body["dimensions"] = endpoint.dimensions
        reply = await self._client.post_json(
            url(endpoint, "/embeddings"),
            body,
            headers=self._headers(endpoint),
            timeout_seconds=endpoint.timeout_seconds,
        )
        items = [as_dict(item, "embedding") for item in as_list(reply.get("data"), "data")]
        items.sort(key=lambda item: as_int(item.get("index")))
        vectors = [as_vector(item.get("embedding"), "embedding") for item in items]
        usage = optional_dict(reply.get("usage"))
        model = reply.get("model")
        return Embeddings(
            vectors,
            Usage(
                input_tokens=as_int(usage.get("prompt_tokens")),
                model_revision=optional_str(model),
            ),
        )

    async def transcribe(self, endpoint: Endpoint, audio: AudioInput) -> Transcript:
        """Request verbose JSON so that the reply contains segment timestamps."""
        data: dict[str, Any] = {"model": endpoint.model, "response_format": "verbose_json"}
        if audio.language:
            data["language"] = audio.language
        reply = await self._client.post_form(
            url(endpoint, "/audio/transcriptions"),
            data,
            {"file": (audio.file_name, audio.data, audio.media_type)},
            headers=self._headers(endpoint),
            timeout_seconds=endpoint.timeout_seconds,
        )
        if "segments" not in reply:
            raise invalid_output("segment timestamps; choose a model with verbose JSON output")
        segments = [
            _segment(as_dict(item, "segment")) for item in as_list(reply["segments"], "segments")
        ]
        duration = reply.get("duration")
        language = reply.get("language")
        return Transcript(
            segments,
            optional_str(language),
            Usage(
                audio_ms=round(float(duration) * MS_PER_SECOND)
                if isinstance(duration, int | float)
                else 0
            ),
        )

    async def generate(self, endpoint: Endpoint, request: GenerateRequest) -> Generation:
        """Send the conversation with function tools."""
        messages = [{"role": "system", "content": request.system}]
        messages += [_message(message) for message in request.messages]
        body = self._chat_body(endpoint, messages, json_output=request.json_output)
        if request.tools:
            body["tools"] = [
                {
                    "type": "function",
                    "function": {
                        "name": tool.name,
                        "description": tool.description,
                        "parameters": tool.parameters,
                    },
                }
                for tool in request.tools
            ]
        message, usage = await self._chat(endpoint, body)
        content = message.get("content")
        calls = []
        for index, raw in enumerate(message.get("tool_calls") or []):
            call = as_dict(raw, "tool call")
            function = as_dict(call.get("function"), "tool call")
            name = function.get("name")
            if not isinstance(name, str):
                raise invalid_output("tool call name")
            call_id = call.get("id")
            calls.append(
                ToolCall(
                    call_id if isinstance(call_id, str) else f"call_{index}",
                    name,
                    parse_arguments(function.get("arguments")),
                )
            )
        return Generation(content if isinstance(content, str) else "", calls, usage)


def _segment(item: dict[str, Any]) -> TranscriptSegment:
    """Convert a segment with times in seconds."""
    start, end, text = item.get("start"), item.get("end"), item.get("text")
    if not isinstance(start, int | float) or not isinstance(end, int | float):
        raise invalid_output("segment timestamps")
    return TranscriptSegment(
        round(start * MS_PER_SECOND),
        round(end * MS_PER_SECOND),
        text.strip() if isinstance(text, str) else "",
    )


def _message(message: Message) -> dict[str, Any]:
    """Convert a gateway message to the chat completion format."""
    if message.role == "tool":
        return {"role": "tool", "tool_call_id": message.tool_call_id, "content": message.content}
    if message.role == "assistant":
        result: dict[str, Any] = {"role": "assistant", "content": message.content or None}
        if message.tool_calls:
            result["tool_calls"] = [
                {
                    "id": call.id,
                    "type": "function",
                    "function": {"name": call.name, "arguments": json.dumps(call.arguments)},
                }
                for call in message.tool_calls
            ]
        return result
    return {"role": "user", "content": message.content}
