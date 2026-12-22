from collections.abc import Sequence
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
from framevory.ai.errors import AiProviderError
from framevory.ai.ports import (
    Completion,
    Embeddings,
    Endpoint,
    GenerateRequest,
    Generation,
    Message,
    ToolCall,
    Usage,
    VisionRequest,
)

LOCAL_ID = "call_"
SCHEMA_KEYS = frozenset(
    {
        "type",
        "format",
        "description",
        "nullable",
        "enum",
        "items",
        "properties",
        "required",
        "minItems",
        "maxItems",
        "minimum",
        "maximum",
    }
)


def _schema(value: Any) -> Any:
    """Keep only the JSON schema keywords that Gemini function declarations accept."""
    if isinstance(value, dict):
        result = {}
        for key, item in value.items():
            if key == "properties" and isinstance(item, dict):
                result[key] = {name: _schema(field) for name, field in item.items()}
            elif key in SCHEMA_KEYS:
                result[key] = _schema(item)
        return result
    if isinstance(value, list):
        return [_schema(item) for item in value]
    return value


def _with_id(body: dict[str, Any], call_id: str | None) -> dict[str, Any]:
    """Add the call ID that Gemini gave; IDs that the adapter made are not sent."""
    return {**body, "id": call_id} if call_id and not call_id.startswith(LOCAL_ID) else body


def _call_part(call: ToolCall) -> dict[str, Any]:
    """Return a function call as Gemini sent it; newer models refuse it without its signature."""
    part = {"functionCall": _with_id({"name": call.name, "args": call.arguments}, call.id)}
    return {**part, "thoughtSignature": call.signature} if call.signature else part


def _contents(messages: Sequence[Message]) -> list[dict[str, Any]]:
    """Convert gateway messages to Gemini contents; results of parallel calls share one turn."""
    contents: list[dict[str, Any]] = []
    previous = ""
    for message in messages:
        if message.role == "tool":
            body = {"name": message.tool_name or "", "response": {"content": message.content}}
            part = {"functionResponse": _with_id(body, message.tool_call_id)}
            if previous == "tool":
                contents[-1]["parts"].append(part)
            else:
                contents.append({"role": "user", "parts": [part]})
        elif message.role == "assistant":
            parts: list[dict[str, Any]] = [{"text": message.content}] if message.content else []
            parts += [_call_part(call) for call in message.tool_calls]
            contents.append({"role": "model", "parts": parts})
        else:
            contents.append({"role": "user", "parts": [{"text": message.content}]})
        previous = message.role
    return contents


class GeminiAdapter(BaseAdapter):
    """Google Gemini API: generateContent and batchEmbedContents."""

    name = "gemini"

    def _headers(self, endpoint: Endpoint) -> dict[str, str]:
        """Return the API key header."""
        return {"x-goog-api-key": endpoint.api_key or ""}

    async def _generate(
        self, endpoint: Endpoint, body: dict[str, Any]
    ) -> tuple[list[dict[str, Any]], Usage]:
        """Send generateContent and return the parts of the first candidate."""
        reply = await self._client.post_json(
            url(endpoint, f"/models/{endpoint.model}:generateContent"),
            body,
            headers=self._headers(endpoint),
            timeout_seconds=endpoint.timeout_seconds,
        )
        candidates = reply.get("candidates")
        if not candidates:
            feedback = reply.get("promptFeedback")
            reason = feedback.get("blockReason") if isinstance(feedback, dict) else None
            raise AiProviderError(
                f"The provider returned no answer ({reason or 'no candidates'})",
                code="ai_refused",
            )
        content = as_dict(
            as_dict(as_list(candidates, "candidates")[0], "candidate").get("content"), "content"
        )
        parts = [as_dict(part, "part") for part in as_list(content.get("parts", []), "parts")]
        metadata = optional_dict(reply.get("usageMetadata"))
        version = reply.get("modelVersion")
        return parts, Usage(
            input_tokens=as_int(metadata.get("promptTokenCount")),
            output_tokens=as_int(metadata.get("candidatesTokenCount")),
            model_revision=optional_str(version),
        )

    def _config(self, endpoint: Endpoint, *, json_output: bool) -> dict[str, Any]:
        """Return the generation settings."""
        config: dict[str, Any] = {"maxOutputTokens": endpoint.max_output_tokens}
        if json_output:
            config["responseMimeType"] = "application/json"
        return config

    async def describe_image(self, endpoint: Endpoint, request: VisionRequest) -> Completion:
        """Send the image as inline data and ask for JSON."""
        body = {
            "systemInstruction": {"parts": [{"text": request.system}]},
            "contents": [
                {
                    "role": "user",
                    "parts": [
                        {"text": request.prompt},
                        {
                            "inlineData": {
                                "mimeType": request.media_type,
                                "data": b64(request.image),
                            }
                        },
                    ],
                }
            ],
            "generationConfig": self._config(endpoint, json_output=True),
        }
        parts, usage = await self._generate(endpoint, body)
        return Completion("".join(str(part.get("text", "")) for part in parts), usage)

    async def embed(self, endpoint: Endpoint, texts: Sequence[str]) -> Embeddings:
        """Embed all texts with one batch request."""
        body = {
            "requests": [
                {"model": f"models/{endpoint.model}", "content": {"parts": [{"text": text}]}}
                for text in texts
            ]
        }
        reply = await self._client.post_json(
            url(endpoint, f"/models/{endpoint.model}:batchEmbedContents"),
            body,
            headers=self._headers(endpoint),
            timeout_seconds=endpoint.timeout_seconds,
        )
        vectors = [
            as_vector(as_dict(item, "embedding").get("values"), "embedding")
            for item in as_list(reply.get("embeddings"), "embeddings")
        ]
        return Embeddings(vectors, Usage())

    async def generate(self, endpoint: Endpoint, request: GenerateRequest) -> Generation:
        """Send the conversation with function declarations."""
        body: dict[str, Any] = {
            "systemInstruction": {"parts": [{"text": request.system}]},
            "contents": _contents(request.messages),
            "generationConfig": self._config(endpoint, json_output=request.json_output),
        }
        if request.tools:
            body["tools"] = [
                {
                    "functionDeclarations": [
                        {
                            "name": tool.name,
                            "description": tool.description,
                            "parameters": _schema(tool.parameters),
                        }
                        for tool in request.tools
                    ]
                }
            ]
        parts, usage = await self._generate(endpoint, body)
        text = "".join(str(part["text"]) for part in parts if "text" in part)
        calls = []
        for index, part in enumerate(part for part in parts if "functionCall" in part):
            call = as_dict(part["functionCall"], "function call")
            name = call.get("name")
            if not isinstance(name, str):
                raise invalid_output("function call name")
            call_id = call.get("id")
            calls.append(
                ToolCall(
                    call_id if isinstance(call_id, str) else f"{LOCAL_ID}{index}",
                    name,
                    parse_arguments(call.get("args", {})),
                    optional_str(part.get("thoughtSignature")),
                )
            )
        return Generation(text, calls, usage)
