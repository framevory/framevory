from collections.abc import Sequence
from typing import Any

from framevory.ai.adapters.base import (
    BaseAdapter,
    as_dict,
    as_int,
    as_list,
    b64,
    invalid_output,
    optional_dict,
    optional_str,
    parse_arguments,
    url,
)
from framevory.ai.errors import AiInputError
from framevory.ai.ports import (
    Completion,
    Endpoint,
    GenerateRequest,
    Generation,
    Message,
    ToolCall,
    Usage,
    VisionRequest,
)

API_VERSION = "2023-06-01"
MAX_IMAGE_BYTES = 5 * 1024 * 1024


def _blocks(message: Message) -> list[dict[str, Any]]:
    """Return the content blocks of one gateway message."""
    if message.role == "tool":
        return [
            {
                "type": "tool_result",
                "tool_use_id": message.tool_call_id,
                "content": message.content,
            }
        ]
    blocks: list[dict[str, Any]] = (
        [{"type": "text", "text": message.content}] if message.content else []
    )
    blocks += [
        {"type": "tool_use", "id": call.id, "name": call.name, "input": call.arguments}
        for call in message.tool_calls
    ]
    return blocks


def _messages(messages: Sequence[Message]) -> list[dict[str, Any]]:
    """Convert messages and merge consecutive turns of one role, as the API requires."""
    result: list[dict[str, Any]] = []
    for message in messages:
        role = "assistant" if message.role == "assistant" else "user"
        blocks = _blocks(message)
        if result and result[-1]["role"] == role:
            result[-1]["content"].extend(blocks)
        else:
            result.append({"role": role, "content": blocks})
    return result


class AnthropicAdapter(BaseAdapter):
    """Anthropic Messages API; it offers vision and tools but no embeddings or audio."""

    name = "anthropic"

    async def _messages(
        self, endpoint: Endpoint, system: str, messages: list[dict[str, Any]], tools: Any = None
    ) -> tuple[list[dict[str, Any]], Usage]:
        """Send one Messages request and return the content blocks."""
        body: dict[str, Any] = {
            "model": endpoint.model,
            "max_tokens": endpoint.max_output_tokens,
            "system": system,
            "messages": messages,
        }
        if tools:
            body["tools"] = tools
        reply = await self._client.post_json(
            url(endpoint, "/messages"),
            body,
            headers={"x-api-key": endpoint.api_key or "", "anthropic-version": API_VERSION},
            timeout_seconds=endpoint.timeout_seconds,
        )
        blocks = [
            as_dict(block, "content block") for block in as_list(reply.get("content"), "content")
        ]
        usage = optional_dict(reply.get("usage"))
        model = reply.get("model")
        return blocks, Usage(
            input_tokens=as_int(usage.get("input_tokens")),
            output_tokens=as_int(usage.get("output_tokens")),
            model_revision=optional_str(model),
        )

    async def describe_image(self, endpoint: Endpoint, request: VisionRequest) -> Completion:
        """Send the image as a base64 block before the instructions."""
        if len(request.image) > MAX_IMAGE_BYTES:
            raise AiInputError("The image is larger than 5 MiB", code="ai_input_too_large")
        content = [
            {
                "type": "image",
                "source": {
                    "type": "base64",
                    "media_type": request.media_type,
                    "data": b64(request.image),
                },
            },
            {"type": "text", "text": request.prompt},
        ]
        blocks, usage = await self._messages(
            endpoint, request.system, [{"role": "user", "content": content}]
        )
        return Completion(
            "".join(str(b.get("text", "")) for b in blocks if b.get("type") == "text"), usage
        )

    async def generate(self, endpoint: Endpoint, request: GenerateRequest) -> Generation:
        """Send the conversation with tools."""
        tools = [
            {"name": tool.name, "description": tool.description, "input_schema": tool.parameters}
            for tool in request.tools
        ]
        blocks, usage = await self._messages(
            endpoint, request.system, _messages(request.messages), tools
        )
        text = "".join(str(b.get("text", "")) for b in blocks if b.get("type") == "text")
        calls = []
        for block in blocks:
            if block.get("type") != "tool_use":
                continue
            call_id, name = block.get("id"), block.get("name")
            if not isinstance(call_id, str) or not isinstance(name, str):
                raise invalid_output("tool call")
            calls.append(ToolCall(call_id, name, parse_arguments(block.get("input", {}))))
        return Generation(text, calls, usage)
