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
    parse_arguments,
    url,
)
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


def _message(message: Message) -> dict[str, Any]:
    """Convert a gateway message to the Ollama chat format."""
    if message.role == "tool":
        return {"role": "tool", "content": message.content, "tool_name": message.tool_name}
    if message.role == "assistant":
        result: dict[str, Any] = {"role": "assistant", "content": message.content}
        if message.tool_calls:
            result["tool_calls"] = [
                {"function": {"name": call.name, "arguments": call.arguments}}
                for call in message.tool_calls
            ]
        return result
    return {"role": "user", "content": message.content}


class OllamaAdapter(BaseAdapter):
    """Ollama native API: /api/chat and /api/embed; it has no transcription endpoint."""

    name = "ollama"

    def _headers(self, endpoint: Endpoint) -> dict[str, str]:
        """Send a bearer key only when a proxy in front of Ollama needs one."""
        return {"Authorization": f"Bearer {endpoint.api_key}"} if endpoint.api_key else {}

    async def _chat(self, endpoint: Endpoint, body: dict[str, Any]) -> tuple[dict[str, Any], Usage]:
        """Send a non-streaming chat request."""
        body = {
            "model": endpoint.model,
            "stream": False,
            "options": {"num_predict": endpoint.max_output_tokens},
            **body,
        }
        reply = await self._client.post_json(
            url(endpoint, "/api/chat"),
            body,
            headers=self._headers(endpoint),
            timeout_seconds=endpoint.timeout_seconds,
        )
        model = reply.get("model")
        return as_dict(reply.get("message"), "message"), Usage(
            input_tokens=as_int(reply.get("prompt_eval_count")),
            output_tokens=as_int(reply.get("eval_count")),
            model_revision=model if isinstance(model, str) else None,
        )

    async def describe_image(self, endpoint: Endpoint, request: VisionRequest) -> Completion:
        """Attach the image to the user message and ask for JSON."""
        message, usage = await self._chat(
            endpoint,
            {
                "format": "json",
                "messages": [
                    {"role": "system", "content": request.system},
                    {"role": "user", "content": request.prompt, "images": [b64(request.image)]},
                ],
            },
        )
        text = message.get("content")
        if not isinstance(text, str):
            raise invalid_output("text")
        return Completion(text, usage)

    async def embed(self, endpoint: Endpoint, texts: Sequence[str]) -> Embeddings:
        """Embed all texts in one request."""
        reply = await self._client.post_json(
            url(endpoint, "/api/embed"),
            {"model": endpoint.model, "input": list(texts)},
            headers=self._headers(endpoint),
            timeout_seconds=endpoint.timeout_seconds,
        )
        vectors = [
            as_vector(vector, "embedding")
            for vector in as_list(reply.get("embeddings"), "embeddings")
        ]
        model = reply.get("model")
        return Embeddings(
            vectors,
            Usage(
                input_tokens=as_int(reply.get("prompt_eval_count")),
                model_revision=model if isinstance(model, str) else None,
            ),
        )

    async def generate(self, endpoint: Endpoint, request: GenerateRequest) -> Generation:
        """Send the conversation with function tools."""
        body: dict[str, Any] = {
            "messages": [{"role": "system", "content": request.system}]
            + [_message(message) for message in request.messages]
        }
        if request.json_output:
            body["format"] = "json"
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
        calls = []
        for index, raw in enumerate(message.get("tool_calls") or []):
            function = as_dict(as_dict(raw, "tool call").get("function"), "tool call")
            name = function.get("name")
            if not isinstance(name, str):
                raise invalid_output("tool call name")
            calls.append(
                ToolCall(f"call_{index}", name, parse_arguments(function.get("arguments", {})))
            )
        content = message.get("content")
        return Generation(content if isinstance(content, str) else "", calls, usage)
