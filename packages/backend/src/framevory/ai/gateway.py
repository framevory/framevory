import asyncio
import hashlib
import io
import logging
import random
import struct
import time
import wave
import zlib
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Protocol
from uuid import UUID

from framevory.ai.description import (
    VISION_PROMPT_VERSION,
    ImageContext,
    ImageDescription,
    parse_description,
    vision_system_prompt,
    vision_user_prompt,
    without_context_echoes,
)
from framevory.ai.errors import (
    AiInputError,
    AiNotConfiguredError,
    AiProviderError,
    AiUnavailableError,
    CapabilityUnsupportedError,
    ProviderNotAllowedError,
)
from framevory.ai.limits import RateLimiter
from framevory.ai.models import ConfiguredBy, UsageStatus
from framevory.ai.plans import Route, TaskLimits, TaskPlan
from framevory.ai.ports import (
    AudioInput,
    Endpoint,
    GenerateRequest,
    Generation,
    Message,
    ProviderAdapter,
    Transcript,
    Usage,
    VisionRequest,
)
from framevory.ai.registry import (
    PROVIDERS,
    AiTask,
    ProviderName,
    provider_allowed,
    provider_supports,
)
from framevory.ai.usage import UsageRecord, UsageSink
from framevory.common.errors import DomainError

logger = logging.getLogger(__name__)

BACKOFF_BASE_SECONDS = 1.0
BACKOFF_MAX_SECONDS = 20.0
HEALTH_PURPOSE = "health_check"
HEALTH_TEXT = "Framevory health check"
HEALTH_IMAGE_SIZE = 32
HEALTH_SAMPLE_RATE = 16_000  # Hz


class TaskPlanner(Protocol):
    """Decides which endpoints serve a task for an organization."""

    async def plan(self, tenant_id: UUID | None, task: AiTask) -> TaskPlan:
        """Return the routes of a task."""

    async def plan_profile(self, profile: str) -> TaskPlan:
        """Return the routes of the embedding configuration with this profile name."""


class AiBudget(Protocol):
    """Refuses AI requests of an organization that used its AI allowance."""

    async def check(self, tenant_id: UUID) -> None:
        """Raise when the organization may not send more AI requests."""


@dataclass(frozen=True)
class Served:
    """Which endpoint answered a request, for provenance and support."""

    provider: ProviderName
    model: str
    model_revision: str | None
    configured_by: ConfiguredBy
    fallback: bool
    usage: Usage


@dataclass(frozen=True)
class DescribedImage:
    """A validated image description with what produced it."""

    description: ImageDescription
    prompt_version: str
    input_sha256: str
    served: Served


@dataclass(frozen=True)
class EmbeddedTexts:
    """One vector per input text, all in the space of one profile."""

    vectors: list[list[float]]
    profile: str | None
    served: Served


@dataclass(frozen=True)
class TranscribedAudio:
    """Timestamped speech with what produced it."""

    transcript: Transcript
    served: Served


@dataclass(frozen=True)
class GeneratedReply:
    """A model turn with what produced it."""

    generation: Generation
    served: Served


@dataclass(frozen=True)
class HealthResult:
    """Whether one endpoint of a task answered a small test request."""

    task: AiTask
    provider: ProviderName
    model: str
    configured_by: ConfiguredBy
    fallback: bool
    ok: bool
    latency_ms: int
    error_code: str | None = None
    detail: str | None = None


def _png(size: int, rgb: tuple[int, int, int]) -> bytes:
    """Encode a small single-color PNG image."""

    def chunk(kind: bytes, data: bytes) -> bytes:
        """Frame one PNG chunk with its length and checksum."""
        return (
            struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
        )

    row = b"\x00" + bytes(rgb) * size
    header = struct.pack(">IIBBBBB", size, size, 8, 2, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", header)
        + chunk(b"IDAT", zlib.compress(row * size))
        + chunk(b"IEND", b"")
    )


def _silent_wav(seconds: float) -> bytes:
    """Encode mono 16-bit silence."""
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as audio:
        audio.setnchannels(1)
        audio.setsampwidth(2)
        audio.setframerate(HEALTH_SAMPLE_RATE)
        audio.writeframes(b"\x00\x00" * int(HEALTH_SAMPLE_RATE * seconds))
    return buffer.getvalue()


HEALTH_IMAGE = _png(HEALTH_IMAGE_SIZE, (40, 120, 200))
HEALTH_AUDIO = _silent_wav(1.0)


async def probe(task: AiTask, adapter: ProviderAdapter, endpoint: Endpoint) -> Usage:
    """Send the smallest useful request for a task and check the answer."""
    if task is AiTask.VISION:
        completion = await adapter.describe_image(
            endpoint,
            VisionRequest(
                HEALTH_IMAGE,
                "image/png",
                "You check that an image service works. Answer in JSON.",
                'Return the JSON object {"ok": true}.',
            ),
        )
        if not completion.text.strip():
            raise AiProviderError("The provider returned no text", code="ai_invalid_output")
        return completion.usage
    if task is AiTask.EMBEDDING:
        result = await adapter.embed(endpoint, [HEALTH_TEXT])
        check_vectors(result.vectors, 1, endpoint.dimensions)
        return result.usage
    if task is AiTask.ASSISTANT:
        generation = await adapter.generate(
            endpoint,
            GenerateRequest("Answer in one word.", [Message("user", "Reply with OK.")]),
        )
        if not generation.text.strip() and not generation.tool_calls:
            raise AiProviderError("The provider returned no text", code="ai_invalid_output")
        return generation.usage
    transcript = await adapter.transcribe(
        endpoint, AudioInput(HEALTH_AUDIO, "audio/wav", "health-check.wav")
    )
    return transcript.usage


def check_vectors(vectors: Sequence[Sequence[float]], count: int, dimensions: int | None) -> None:
    """Refuse embeddings whose number or size does not match the request and profile."""
    if len(vectors) != count:
        raise AiProviderError(
            f"The provider returned {len(vectors)} vectors for {count} texts",
            code="ai_invalid_output",
        )
    if dimensions is not None and any(len(vector) != dimensions for vector in vectors):
        raise AiProviderError(
            f"The provider vectors do not have the {dimensions} dimensions of the profile",
            code="ai_invalid_output",
        )


class AiGateway:
    """Send AI requests through policy, limits, retries and fallback, and account for usage."""

    def __init__(
        self,
        planner: TaskPlanner,
        adapters: Mapping[ProviderName, ProviderAdapter],
        limiter: RateLimiter,
        usage: UsageSink,
        *,
        budget: AiBudget | None = None,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        clock: Callable[[], float] = time.monotonic,
        jitter: Callable[[], float] = random.random,
    ) -> None:
        self._planner = planner
        self._adapters = adapters
        self._limiter = limiter
        self._usage = usage
        self._budget = budget
        self._sleep = sleep
        self._clock = clock
        self._jitter = jitter

    async def describe_image(
        self,
        tenant_id: UUID | None,
        image: bytes,
        media_type: str,
        context: ImageContext,
        *,
        purpose: str = "indexing",
        idempotency_key: str | None = None,
        language: str = "English",
    ) -> DescribedImage:
        """Describe one image and validate the reply against the description schema."""
        plan = await self._planner.plan(tenant_id, AiTask.VISION)
        _check_size(len(image), plan.limits)
        request = VisionRequest(
            image, media_type, vision_system_prompt(language), vision_user_prompt(context)
        )

        def accepts(route: Route) -> AiInputError | None:
            """Refuse image formats that the provider does not read."""
            if media_type in PROVIDERS[route.endpoint.provider].image_types:
                return None
            return AiInputError(f"{route.endpoint.provider} does not accept {media_type} images")

        async def call(
            adapter: ProviderAdapter, endpoint: Endpoint
        ) -> tuple[ImageDescription, Usage]:
            """Ask for a description and validate it."""
            completion = await adapter.describe_image(endpoint, request)
            return without_context_echoes(
                parse_description(completion.text), context
            ), completion.usage

        description, served = await self._run(
            plan, tenant_id, purpose, idempotency_key, call, accepts
        )
        return DescribedImage(
            description, VISION_PROMPT_VERSION, hashlib.sha256(image).hexdigest(), served
        )

    async def embed(
        self,
        tenant_id: UUID | None,
        texts: Sequence[str],
        *,
        purpose: str = "indexing",
        idempotency_key: str | None = None,
        profile: str | None = None,
    ) -> EmbeddedTexts:
        """Embed texts with a profile, by default the configured one; fallback uses its model."""
        if not texts:
            raise AiInputError("There is no text to embed")
        plan = await (
            self._planner.plan_profile(profile)
            if profile is not None
            else self._planner.plan(tenant_id, AiTask.EMBEDDING)
        )
        _check_size(sum(len(text.encode()) for text in texts), plan.limits)

        async def call(
            adapter: ProviderAdapter, endpoint: Endpoint
        ) -> tuple[list[list[float]], Usage]:
            """Embed and check the vector shape."""
            result = await adapter.embed(endpoint, texts)
            check_vectors(result.vectors, len(texts), endpoint.dimensions)
            return result.vectors, result.usage

        vectors, served = await self._run(plan, tenant_id, purpose, idempotency_key, call)
        return EmbeddedTexts(vectors, plan.profile, served)

    async def transcribe(
        self,
        tenant_id: UUID | None,
        audio: AudioInput,
        *,
        purpose: str = "indexing",
        idempotency_key: str | None = None,
    ) -> TranscribedAudio:
        """Return timestamped speech segments."""
        plan = await self._planner.plan(tenant_id, AiTask.TRANSCRIPTION)
        _check_size(len(audio.data), plan.limits)

        async def call(adapter: ProviderAdapter, endpoint: Endpoint) -> tuple[Transcript, Usage]:
            """Transcribe the audio."""
            result = await adapter.transcribe(endpoint, audio)
            return result, result.usage

        transcript, served = await self._run(plan, tenant_id, purpose, idempotency_key, call)
        return TranscribedAudio(transcript, served)

    async def generate(
        self,
        tenant_id: UUID | None,
        request: GenerateRequest,
        *,
        purpose: str = "assistant",
        idempotency_key: str | None = None,
    ) -> GeneratedReply:
        """Continue a conversation; tool calls come back for the caller to authorize."""
        plan = await self._planner.plan(tenant_id, AiTask.ASSISTANT)
        size = len(request.system.encode()) + sum(
            len(message.content.encode()) for message in request.messages
        )
        _check_size(size, plan.limits)

        async def call(adapter: ProviderAdapter, endpoint: Endpoint) -> tuple[Generation, Usage]:
            """Generate one model turn."""
            result = await adapter.generate(endpoint, request)
            return result, result.usage

        generation, served = await self._run(plan, tenant_id, purpose, idempotency_key, call)
        return GeneratedReply(generation, served)

    async def available(self, tenant_id: UUID | None, task: AiTask) -> bool:
        """Return whether a task has a configured route that the mode allows."""
        try:
            plan = await self._planner.plan(tenant_id, task)
        except AiNotConfiguredError:
            return False
        return any(_refusal(plan, route) is None for route in plan.routes)

    async def check(self, task: AiTask, tenant_id: UUID | None = None) -> list[HealthResult]:
        """Send a small test request to each endpoint of a task, without retries."""
        return await self.check_plan(await self._planner.plan(tenant_id, task), tenant_id)

    async def check_plan(self, plan: TaskPlan, tenant_id: UUID | None = None) -> list[HealthResult]:
        """Send a small test request to each endpoint of a plan, which may not be stored yet."""
        return [await self._check_route(plan, route, tenant_id) for route in plan.routes]

    async def _run[R](
        self,
        plan: TaskPlan,
        tenant_id: UUID | None,
        purpose: str,
        idempotency_key: str | None,
        call: Callable[[ProviderAdapter, Endpoint], Awaitable[tuple[R, Usage]]],
        accepts: Callable[[Route], AiInputError | None] | None = None,
    ) -> tuple[R, Served]:
        """Try the primary route, then the fallback after a transient failure."""
        if tenant_id is not None and self._budget is not None:
            await self._budget.check(tenant_id)
        failure: AiUnavailableError | None = None
        for route in plan.routes:
            refusal = _refusal(plan, route) or (accepts(route) if accepts else None)
            if refusal is not None:
                if route.fallback:
                    logger.warning("Fallback for %s skipped: %s", plan.task, refusal.code)
                    continue
                raise refusal
            try:
                result, usage, latency_ms = await self._attempts(plan, route, call)
            except AiUnavailableError as exc:
                failure = exc
                await self._record(plan, route, tenant_id, purpose, error=exc)
                continue
            except DomainError as exc:
                await self._record(plan, route, tenant_id, purpose, error=exc)
                raise
            await self._record(
                plan,
                route,
                tenant_id,
                purpose,
                usage=usage,
                latency_ms=latency_ms,
                idempotency_key=idempotency_key,
            )
            endpoint = route.endpoint
            return result, Served(
                endpoint.provider,
                endpoint.model,
                usage.model_revision,
                route.configured_by,
                route.fallback,
                usage,
            )
        if failure is None:
            raise AiNotConfiguredError(f"No usable provider is configured for {plan.task}")
        raise failure

    async def _attempts[R](
        self,
        plan: TaskPlan,
        route: Route,
        call: Callable[[ProviderAdapter, Endpoint], Awaitable[tuple[R, Usage]]],
    ) -> tuple[R, Usage, int]:
        """Call one endpoint, retrying transient failures with backoff."""
        adapter = self._adapters[route.endpoint.provider]
        attempt = 0
        while True:
            await self._admit(plan.limits, route)
            started = self._clock()
            try:
                result, usage = await call(adapter, route.endpoint)
            except AiUnavailableError as exc:
                if attempt >= plan.limits.max_retries:
                    raise
                await self._sleep(self._delay(attempt, exc.retry_after))
                attempt += 1
                continue
            return result, usage, round((self._clock() - started) * 1000)

    async def _check_route(
        self, plan: TaskPlan, route: Route, tenant_id: UUID | None
    ) -> HealthResult:
        """Probe one endpoint and report the outcome instead of raising."""
        endpoint = route.endpoint
        started = self._clock()
        try:
            refusal = _refusal(plan, route)
            if refusal is not None:
                raise refusal
            await self._admit(plan.limits, route)
            usage = await probe(plan.task, self._adapters[endpoint.provider], endpoint)
        except DomainError as exc:
            await self._record(plan, route, tenant_id, HEALTH_PURPOSE, error=exc)
            return HealthResult(
                plan.task,
                endpoint.provider,
                endpoint.model,
                route.configured_by,
                route.fallback,
                ok=False,
                latency_ms=round((self._clock() - started) * 1000),
                error_code=exc.code,
                detail=exc.detail,
            )
        latency_ms = round((self._clock() - started) * 1000)
        await self._record(
            plan, route, tenant_id, HEALTH_PURPOSE, usage=usage, latency_ms=latency_ms
        )
        return HealthResult(
            plan.task,
            endpoint.provider,
            endpoint.model,
            route.configured_by,
            route.fallback,
            ok=True,
            latency_ms=latency_ms,
        )

    async def _admit(self, limits: TaskLimits, route: Route) -> None:
        """Apply the configured request rate of a route."""
        if limits.requests_per_minute is not None:
            await self._limiter.acquire(route.rate_scope, limits.requests_per_minute)

    def _delay(self, attempt: int, retry_after: float | None) -> float:
        """Return the wait before the next attempt: the provider's hint or backoff with jitter."""
        if retry_after is not None:
            return min(retry_after, BACKOFF_MAX_SECONDS)
        backoff = min(BACKOFF_BASE_SECONDS * 2.0**attempt, BACKOFF_MAX_SECONDS)
        return backoff * (0.5 + self._jitter() / 2)

    async def _record(
        self,
        plan: TaskPlan,
        route: Route,
        tenant_id: UUID | None,
        purpose: str,
        *,
        usage: Usage | None = None,
        latency_ms: int = 0,
        error: DomainError | None = None,
        idempotency_key: str | None = None,
    ) -> None:
        """Account for one route outcome; instance-level checks have no organization."""
        if tenant_id is None:
            return
        await self._usage.record(
            UsageRecord(
                tenant_id=tenant_id,
                task=plan.task,
                purpose=purpose,
                provider=route.endpoint.provider,
                model=route.endpoint.model,
                configured_by=route.configured_by,
                status=UsageStatus.FAILED if error else UsageStatus.SUCCEEDED,
                usage=usage or Usage(),
                latency_ms=latency_ms,
                fallback=route.fallback,
                error_code=error.code if error else None,
                pricing=route.pricing,
                idempotency_key=None if error else idempotency_key,
            )
        )


def _refusal(plan: TaskPlan, route: Route) -> DomainError | None:
    """Check a route against the mode and the provider capabilities again."""
    provider = route.endpoint.provider
    if not provider_allowed(plan.mode, provider):
        return ProviderNotAllowedError(f"{provider} is not allowed in {plan.mode} mode")
    if not provider_supports(provider, plan.task):
        return CapabilityUnsupportedError(f"{provider} does not support {plan.task}")
    return None


def _check_size(size: int, limits: TaskLimits) -> None:
    """Refuse inputs above the configured limit before any provider request."""
    if size > limits.max_input_bytes:
        raise AiInputError(
            f"The input has {size} bytes; the limit is {limits.max_input_bytes}",
            code="ai_input_too_large",
        )
