from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path

import httpx
import pytest

from framevory.ai.errors import AiProviderError
from framevory.ai.ports import (
    AudioInput,
    Completion,
    Embeddings,
    Endpoint,
    GenerateRequest,
    Generation,
    ProviderAdapter,
    Transcript,
    Usage,
    VisionRequest,
)
from framevory.ai.registry import AiTask, ProviderName
from framevory.install.checks import check_ai, check_connections, check_storage, endpoints
from framevory.install.files import InstallDir
from install_support import OPENAI_AI, answers


@dataclass
class ScriptedAdapter:
    """Answer every probe, or fail with one error."""

    error: Exception | None = None
    calls: list[Endpoint] = field(default_factory=list)

    def _call(self, endpoint: Endpoint) -> None:
        """Remember the request and fail when told to."""
        self.calls.append(endpoint)
        if self.error is not None:
            raise self.error

    async def describe_image(self, endpoint: Endpoint, request: VisionRequest) -> Completion:
        """Return a short JSON answer."""
        self._call(endpoint)
        return Completion('{"ok": true}', Usage())

    async def embed(self, endpoint: Endpoint, texts: Sequence[str]) -> Embeddings:
        """Return one vector of the requested size per text."""
        self._call(endpoint)
        return Embeddings([[0.5] * (endpoint.dimensions or 4) for _ in texts], Usage())

    async def transcribe(self, endpoint: Endpoint, audio: AudioInput) -> Transcript:
        """Return an empty transcript."""
        self._call(endpoint)
        return Transcript([], None, Usage())

    async def generate(self, endpoint: Endpoint, request: GenerateRequest) -> Generation:
        """Return a short answer."""
        self._call(endpoint)
        return Generation("OK", [], Usage())


type Factory = Callable[[httpx.AsyncClient], Mapping[ProviderName, ProviderAdapter]]


def using(adapter: ScriptedAdapter) -> Factory:
    """Return an adapter factory for check_ai."""

    def build(http: httpx.AsyncClient) -> Mapping[ProviderName, ProviderAdapter]:
        """Return the scripted adapter for OpenAI."""
        return {ProviderName.OPENAI: adapter}

    return build


@pytest.fixture
def folder(tmp_path: Path) -> InstallDir:
    """Return an empty installation folder."""
    return InstallDir(tmp_path)


async def test_bundled_storage_is_not_checked(folder: InstallDir) -> None:
    """The bundled store is not tested before it starts."""
    assert await check_storage(answers(), folder) is None


async def test_no_ai_means_no_checks(folder: InstallDir) -> None:
    """Without external storage and AI there is nothing to test."""
    assert await check_connections(answers(), folder) == []


async def test_each_task_gets_one_request(folder: InstallDir) -> None:
    """Each chosen task gets one request with its model and size."""
    adapter = ScriptedAdapter()
    results = await check_ai(answers(ai=OPENAI_AI), folder, using(adapter))

    assert [(result.name, result.ok) for result in results] == [
        ("ai.vision", True),
        ("ai.embedding", True),
    ]
    assert {call.model for call in adapter.calls} == {"vision-model", "embed-model"}
    assert adapter.calls[1].dimensions == 8


async def test_failures_carry_codes_only(folder: InstallDir) -> None:
    """Failures report error codes and never messages with secrets."""
    adapter = ScriptedAdapter(AiProviderError("key sk-test-key refused", code="ai_auth_failed"))
    results = await check_ai(answers(ai=OPENAI_AI), folder, using(adapter))

    assert {result.error_code for result in results} == {"ai_auth_failed"}
    assert "sk-test-key" not in repr(results)


async def test_unexpected_errors_are_unavailable(folder: InstallDir) -> None:
    """Unexpected errors become the unavailable code."""
    adapter = ScriptedAdapter(RuntimeError("boom"))
    results = await check_ai(answers(ai=OPENAI_AI), folder, using(adapter))

    assert {result.error_code for result in results} == {"unavailable"}


def test_endpoints_use_the_stored_key(folder: InstallDir) -> None:
    """A missing key in the answers uses the stored key."""
    folder.write_secret("ai_default", "stored-key")
    ai = {key: value for key, value in OPENAI_AI.items() if key != "api_key"}

    resolved = endpoints(answers(ai=ai), folder)

    assert resolved[AiTask.VISION].api_key == "stored-key"
    assert resolved[AiTask.VISION].base_url == "https://api.openai.com/v1"
    assert resolved[AiTask.EMBEDDING].dimensions == 8


def test_endpoints_prefer_a_new_key(folder: InstallDir) -> None:
    """A new key replaces the stored key."""
    folder.write_secret("ai_default", "stored-key")

    assert endpoints(answers(ai=OPENAI_AI), folder)[AiTask.VISION].api_key == "sk-test-key"
