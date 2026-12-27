from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any, Literal, Protocol

from framevory.ai.registry import AiTask, ProviderName


@dataclass(frozen=True)
class Endpoint:
    """A resolved provider endpoint with its credentials; never serialize it."""

    provider: ProviderName
    model: str
    base_url: str
    api_key: str | None = field(default=None, repr=False)
    timeout_seconds: float = 60.0
    max_output_tokens: int = 4096
    dimensions: int | None = None


@dataclass(frozen=True)
class Usage:
    """What one provider request consumed, as the provider reports it."""

    input_tokens: int = 0
    output_tokens: int = 0
    audio_ms: int = 0
    model_revision: str | None = None


@dataclass(frozen=True)
class VisionRequest:
    """One image with instructions; the reply must be a JSON object."""

    image: bytes = field(repr=False)
    media_type: str
    system: str
    prompt: str


@dataclass(frozen=True)
class Completion:
    """Text that a model returned."""

    text: str
    usage: Usage


@dataclass(frozen=True)
class Embeddings:
    """One vector per input text, in input order."""

    vectors: list[list[float]]
    usage: Usage


@dataclass(frozen=True)
class AudioInput:
    """Audio to transcribe."""

    data: bytes = field(repr=False)
    media_type: str
    file_name: str = "audio.wav"
    language: str | None = None


@dataclass(frozen=True)
class TranscriptSegment:
    """Text spoken between two offsets in milliseconds."""

    start_ms: int
    end_ms: int
    text: str


@dataclass(frozen=True)
class Transcript:
    """Timestamped speech segments."""

    segments: list[TranscriptSegment]
    language: str | None
    usage: Usage


@dataclass(frozen=True)
class ToolCall:
    """A function call that a model asks for; its provider gets an opaque signature back."""

    id: str
    name: str
    arguments: dict[str, Any]
    signature: str | None = field(default=None, repr=False)


@dataclass(frozen=True)
class Message:
    """One turn of a conversation; tool turns carry results as untrusted data."""

    role: Literal["user", "assistant", "tool"]
    content: str = ""
    tool_calls: tuple[ToolCall, ...] = ()
    tool_call_id: str | None = None
    tool_name: str | None = None


@dataclass(frozen=True)
class Tool:
    """A function that the model may call, described by a JSON schema."""

    name: str
    description: str
    parameters: dict[str, Any]


@dataclass(frozen=True)
class GenerateRequest:
    """A conversation for a text model."""

    system: str
    messages: Sequence[Message]
    tools: Sequence[Tool] = ()
    json_output: bool = False


@dataclass(frozen=True)
class Generation:
    """Text and tool calls that a model returned."""

    text: str
    tool_calls: list[ToolCall]
    usage: Usage


@dataclass(frozen=True)
class ModelInfo:
    """A model that a provider offers; tasks is None when the provider does not say."""

    id: str
    name: str | None = None
    tasks: frozenset[AiTask] | None = None

    def fits(self, task: AiTask) -> bool:
        """Return whether the model can do a task, as far as the provider says."""
        return self.tasks is None or task in self.tasks


class ProviderAdapter(Protocol):
    """Translate gateway requests into one provider's HTTP API."""

    async def describe_image(self, endpoint: Endpoint, request: VisionRequest) -> Completion:
        """Ask a vision model about one image."""
        ...

    async def embed(self, endpoint: Endpoint, texts: Sequence[str]) -> Embeddings:
        """Return one embedding per text."""
        ...

    async def transcribe(self, endpoint: Endpoint, audio: AudioInput) -> Transcript:
        """Return timestamped speech segments."""
        ...

    async def generate(self, endpoint: Endpoint, request: GenerateRequest) -> Generation:
        """Continue a conversation, possibly with tool calls."""
        ...
