import base64
import json
from collections.abc import Sequence
from typing import Any

from framevory.ai.errors import AiProviderError, CapabilityUnsupportedError
from framevory.ai.http import ProviderClient
from framevory.ai.ports import (
    AudioInput,
    Completion,
    Embeddings,
    Endpoint,
    GenerateRequest,
    Generation,
    Transcript,
    VisionRequest,
)


def invalid_output(what: str) -> AiProviderError:
    """Return the error for a provider reply that lacks an expected part."""
    return AiProviderError(f"The provider reply has no valid {what}", code="ai_invalid_output")


def as_dict(value: Any, what: str) -> dict[str, Any]:
    """Return value if it is a JSON object."""
    if not isinstance(value, dict):
        raise invalid_output(what)
    return value


def as_list(value: Any, what: str) -> list[Any]:
    """Return value if it is a JSON array."""
    if not isinstance(value, list):
        raise invalid_output(what)
    return value


def optional_dict(value: Any) -> dict[str, Any]:
    """Return value if it is a JSON object, else an empty object."""
    return value if isinstance(value, dict) else {}


def optional_str(value: Any) -> str | None:
    """Return value if it is a string."""
    return value if isinstance(value, str) else None


def as_int(value: Any) -> int:
    """Return a token count, treating a missing value as zero."""
    return value if isinstance(value, int) and value >= 0 else 0


def as_vector(value: Any, what: str) -> list[float]:
    """Return a list of numbers."""
    items = as_list(value, what)
    if not items or not all(isinstance(item, int | float) for item in items):
        raise invalid_output(what)
    return [float(item) for item in items]


def parse_arguments(value: Any) -> dict[str, Any]:
    """Return tool call arguments given as an object or as a JSON string."""
    if isinstance(value, str):
        try:
            value = json.loads(value) if value else {}
        except ValueError as exc:
            raise invalid_output("tool call arguments") from exc
    return as_dict(value, "tool call arguments")


def b64(data: bytes) -> str:
    """Encode bytes for a JSON body."""
    return base64.b64encode(data).decode("ascii")


def url(endpoint: Endpoint, path: str) -> str:
    """Join the endpoint base address and a path."""
    return endpoint.base_url.rstrip("/") + path


class BaseAdapter:
    """Adapter defaults: every task is unsupported until a subclass implements it."""

    name = "provider"

    def __init__(self, client: ProviderClient) -> None:
        self._client = client

    def _unsupported(self, task: str) -> CapabilityUnsupportedError:
        """Return the error for a task this provider cannot do."""
        return CapabilityUnsupportedError(f"{self.name} does not support {task}")

    async def describe_image(self, endpoint: Endpoint, request: VisionRequest) -> Completion:
        """Ask a vision model about one image."""
        raise self._unsupported("vision")

    async def embed(self, endpoint: Endpoint, texts: Sequence[str]) -> Embeddings:
        """Return one embedding per text."""
        raise self._unsupported("embedding")

    async def transcribe(self, endpoint: Endpoint, audio: AudioInput) -> Transcript:
        """Return timestamped speech segments."""
        raise self._unsupported("transcription")

    async def generate(self, endpoint: Endpoint, request: GenerateRequest) -> Generation:
        """Continue a conversation, possibly with tool calls."""
        raise self._unsupported("assistant")
