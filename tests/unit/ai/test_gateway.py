import hashlib
import json
from collections.abc import Sequence
from dataclasses import dataclass, field
from decimal import Decimal
from uuid import UUID, uuid4

import pytest

from framevory.ai.description import VISION_PROMPT_VERSION, ImageContext
from framevory.ai.errors import (
    AiInputError,
    AiProviderError,
    AiUnavailableError,
    CapabilityUnsupportedError,
    ProviderNotAllowedError,
)
from framevory.ai.gateway import HEALTH_PURPOSE, AiGateway
from framevory.ai.models import ConfiguredBy, UsageStatus
from framevory.ai.ports import (
    AudioInput,
    Completion,
    Embeddings,
    Endpoint,
    GenerateRequest,
    Generation,
    Message,
    Transcript,
    Usage,
    VisionRequest,
)
from framevory.ai.registry import AiMode, AiTask, ProviderName
from framevory.ai.settings import Route, TaskLimits, TaskPlan
from framevory.ai.usage import UsageRecord
from framevory.config.schema import AiPricing
from framevory.quotas.errors import AiQuotaExceededError

TENANT = uuid4()
GOOD_DESCRIPTION = json.dumps(
    {"description": "A red bicycle against a wall.", "objects": ["bicycle"], "language": "en"}
)
type Outcome = str | list[list[float]] | Exception


@dataclass
class FakeAdapter:
    """Return scripted outcomes in order and remember every request."""

    outcomes: list[Outcome] = field(default_factory=list)
    calls: list[Endpoint] = field(default_factory=list)

    def _next(self, endpoint: Endpoint) -> Outcome:
        """Pop the next scripted outcome."""
        self.calls.append(endpoint)
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    async def describe_image(self, endpoint: Endpoint, request: VisionRequest) -> Completion:
        """Return scripted text."""
        text = self._next(endpoint)
        assert isinstance(text, str)
        return Completion(text, Usage(1000, 200, model_revision=f"{endpoint.model}-rev"))

    async def embed(self, endpoint: Endpoint, texts: Sequence[str]) -> Embeddings:
        """Return scripted vectors."""
        vectors = self._next(endpoint)
        assert isinstance(vectors, list)
        return Embeddings(vectors, Usage(len(texts)))

    async def transcribe(self, endpoint: Endpoint, audio: AudioInput) -> Transcript:
        """Return an empty transcript."""
        self._next(endpoint)
        return Transcript([], None, Usage(audio_ms=1000))

    async def generate(self, endpoint: Endpoint, request: GenerateRequest) -> Generation:
        """Return scripted text."""
        text = self._next(endpoint)
        assert isinstance(text, str)
        return Generation(text, [], Usage(10, 2))


@dataclass
class FakePlanner:
    """Return a fixed plan."""

    plan_value: TaskPlan
    mode_value: AiMode = AiMode.HYBRID

    @property
    def mode(self) -> AiMode:
        """Return the configured mode."""
        return self.mode_value

    async def plan(self, tenant_id: UUID | None, task: AiTask) -> TaskPlan:
        """Return the plan with the requested task."""
        return TaskPlan(task, self.plan_value.limits, self.plan_value.routes, "text-v1")

    async def plan_profile(self, profile: str) -> TaskPlan:
        """Return the plan for an embedding profile."""
        return TaskPlan(AiTask.EMBEDDING, self.plan_value.limits, self.plan_value.routes, profile)


@dataclass
class FakeLimiter:
    """Refuse scopes listed as exhausted."""

    exhausted: set[str] = field(default_factory=set)
    acquired: list[str] = field(default_factory=list)

    async def acquire(self, scope: str, per_minute: int) -> None:
        """Count or refuse."""
        if scope in self.exhausted:
            raise AiUnavailableError("limit", code="ai_rate_limited", retry_after=30)
        self.acquired.append(scope)


@dataclass
class FakeUsage:
    """Keep usage records in memory."""

    records: list[UsageRecord] = field(default_factory=list)

    async def record(self, record: UsageRecord) -> None:
        """Remember a record."""
        self.records.append(record)


def route(
    provider: ProviderName = ProviderName.OPENAI,
    *,
    fallback: bool = False,
    pricing: AiPricing | None = None,
    dimensions: int | None = None,
) -> Route:
    """Return a route to a fake endpoint."""
    return Route(
        Endpoint(provider, f"{provider}-model", f"http://{provider}.test", dimensions=dimensions),
        ConfiguredBy.INSTANCE,
        f"instance:task:{'fallback' if fallback else 'primary'}",
        pricing=pricing,
        fallback=fallback,
    )


@dataclass
class Harness:
    """A gateway wired to fakes."""

    gateway: AiGateway
    adapters: dict[ProviderName, FakeAdapter]
    limiter: FakeLimiter
    usage: FakeUsage
    sleeps: list[float]


class FakeBudget:
    """Refuses every organization in the refused set."""

    def __init__(self, *refused: UUID) -> None:
        self.refused = set(refused)
        self.checked: list[UUID] = []

    async def check(self, tenant_id: UUID) -> None:
        """Record the check and refuse listed organizations."""
        self.checked.append(tenant_id)
        if tenant_id in self.refused:
            raise AiQuotaExceededError


def harness(
    *routes: Route,
    mode: AiMode = AiMode.HYBRID,
    limits: TaskLimits | None = None,
    budget: FakeBudget | None = None,
) -> Harness:
    """Build a gateway with one fake adapter per provider."""
    adapters = {provider: FakeAdapter() for provider in ProviderName}
    limiter = FakeLimiter()
    usage = FakeUsage()
    sleeps: list[float] = []

    async def sleep(seconds: float) -> None:
        """Record a wait instead of waiting."""
        sleeps.append(seconds)

    planner = FakePlanner(TaskPlan(AiTask.VISION, limits or TaskLimits(), tuple(routes)), mode)
    gateway = AiGateway(
        planner, adapters, limiter, usage, budget=budget, sleep=sleep, jitter=lambda: 1.0
    )
    return Harness(gateway, adapters, limiter, usage, sleeps)


async def describe(h: Harness, media_type: str = "image/png") -> object:
    """Describe a small fake image for the test tenant."""
    return await h.gateway.describe_image(
        TENANT, b"image-bytes", media_type, ImageContext(file_name="bike.png"), idempotency_key="k1"
    )


async def test_description_is_validated_and_accounted() -> None:
    """A good reply gives a typed description, provenance and a priced usage event."""
    pricing = AiPricing(input_per_million_tokens=Decimal(2), output_per_million_tokens=Decimal(8))
    h = harness(route(pricing=pricing))
    h.adapters[ProviderName.OPENAI].outcomes = [GOOD_DESCRIPTION]
    result = await h.gateway.describe_image(
        TENANT, b"image-bytes", "image/png", ImageContext(), idempotency_key="job-1:vision"
    )
    assert result.description.objects == ["bicycle"]
    assert result.prompt_version == VISION_PROMPT_VERSION
    assert result.input_sha256 == hashlib.sha256(b"image-bytes").hexdigest()
    assert result.served.model_revision == "openai-model-rev"
    assert not result.served.fallback
    [record] = h.usage.records
    assert record.status is UsageStatus.SUCCEEDED
    assert record.idempotency_key == "job-1:vision"
    assert record.estimated_cost == Decimal("0.0036")
    assert record.pricing is pricing


async def test_spent_ai_budget_stops_requests_before_any_provider_call() -> None:
    """An organization over its AI cost quota gets ai_quota_exceeded and no request is sent."""
    budget = FakeBudget(TENANT)
    h = harness(route(), budget=budget)
    with pytest.raises(AiQuotaExceededError) as caught:
        await describe(h)
    assert caught.value.code == "ai_quota_exceeded"
    assert budget.checked == [TENANT]
    assert (h.adapters[ProviderName.OPENAI].calls, h.usage.records) == ([], [])


async def test_budget_lets_other_organizations_through() -> None:
    """The budget is checked per organization."""
    budget = FakeBudget(uuid4())
    h = harness(route(), budget=budget)
    h.adapters[ProviderName.OPENAI].outcomes = [GOOD_DESCRIPTION]
    await describe(h)
    assert budget.checked == [TENANT]


async def test_invalid_json_is_a_permanent_failure() -> None:
    """A reply that does not match the schema is refused and not sent to the fallback."""
    h = harness(route(), route(ProviderName.GEMINI, fallback=True))
    h.adapters[ProviderName.OPENAI].outcomes = ['{"objects": []}']
    with pytest.raises(AiProviderError) as caught:
        await describe(h)
    assert caught.value.code == "ai_invalid_output"
    assert h.adapters[ProviderName.GEMINI].calls == []
    [record] = h.usage.records
    assert (record.status, record.error_code) == (UsageStatus.FAILED, "ai_invalid_output")
    assert record.idempotency_key is None


async def test_transient_failures_are_retried_with_backoff() -> None:
    """Timeouts are retried with growing waits, and a provider hint wins."""
    h = harness(route(), limits=TaskLimits(max_retries=3))
    h.adapters[ProviderName.OPENAI].outcomes = [
        AiUnavailableError("slow", code="ai_timeout"),
        AiUnavailableError("slow", code="ai_timeout"),
        AiUnavailableError("busy", code="ai_rate_limited", retry_after=7),
        GOOD_DESCRIPTION,
    ]
    await describe(h)
    assert h.sleeps == [1.0, 2.0, 7.0]
    assert len(h.usage.records) == 1


async def test_fallback_serves_after_retries_run_out() -> None:
    """The fallback answers when the primary stays unavailable; both outcomes are recorded."""
    h = harness(
        route(), route(ProviderName.GEMINI, fallback=True), limits=TaskLimits(max_retries=1)
    )
    h.adapters[ProviderName.OPENAI].outcomes = [AiUnavailableError(), AiUnavailableError()]
    h.adapters[ProviderName.GEMINI].outcomes = [GOOD_DESCRIPTION]
    result = await describe(h)
    assert result.served.provider is ProviderName.GEMINI  # type: ignore[attr-defined]
    assert result.served.fallback  # type: ignore[attr-defined]
    statuses = [(record.provider, record.status, record.fallback) for record in h.usage.records]
    assert statuses == [
        (ProviderName.OPENAI, UsageStatus.FAILED, False),
        (ProviderName.GEMINI, UsageStatus.SUCCEEDED, True),
    ]


async def test_disallowed_fallback_is_denied() -> None:
    """A fallback outside the mode is never called, even when the primary is down."""
    h = harness(
        route(),
        route(ProviderName.OLLAMA, fallback=True),
        mode=AiMode.EXTERNAL,
        limits=TaskLimits(max_retries=0),
    )
    h.adapters[ProviderName.OPENAI].outcomes = [AiUnavailableError("down")]
    with pytest.raises(AiUnavailableError, match="down"):
        await describe(h)
    assert h.adapters[ProviderName.OLLAMA].calls == []
    assert [record.provider for record in h.usage.records] == [ProviderName.OPENAI]


async def test_primary_outside_the_mode_is_refused() -> None:
    """A route that the mode no longer permits fails closed before any request."""
    h = harness(route(ProviderName.OLLAMA), mode=AiMode.EXTERNAL)
    with pytest.raises(ProviderNotAllowedError):
        await describe(h)
    assert h.adapters[ProviderName.OLLAMA].calls == []


async def test_permanent_errors_do_not_use_the_fallback() -> None:
    """A rejected key is a configuration problem, not an outage."""
    h = harness(route(), route(ProviderName.GEMINI, fallback=True))
    h.adapters[ProviderName.OPENAI].outcomes = [AiProviderError("bad key", code="ai_auth_failed")]
    with pytest.raises(AiProviderError):
        await describe(h)
    assert h.adapters[ProviderName.GEMINI].calls == []


async def test_rate_limit_refuses_without_a_request() -> None:
    """The configured rate stops requests before they reach the provider."""
    h = harness(route(), limits=TaskLimits(requests_per_minute=5))
    h.limiter.exhausted.add("instance:task:primary")
    with pytest.raises(AiUnavailableError) as caught:
        await describe(h)
    assert caught.value.code == "ai_rate_limited"
    assert h.adapters[ProviderName.OPENAI].calls == []


async def test_inputs_over_the_limit_are_refused_first() -> None:
    """Large inputs fail before any request or usage."""
    h = harness(route(), limits=TaskLimits(max_input_bytes=4))
    with pytest.raises(AiInputError) as caught:
        await describe(h)
    assert caught.value.code == "ai_input_too_large"
    assert h.usage.records == []


async def test_image_types_follow_the_provider() -> None:
    """A format the primary cannot read is refused; a fallback that cannot read it is skipped."""
    h = harness(route(ProviderName.OLLAMA))
    with pytest.raises(AiInputError):
        await describe(h, "image/webp")
    h = harness(
        route(), route(ProviderName.OLLAMA, fallback=True), limits=TaskLimits(max_retries=0)
    )
    h.adapters[ProviderName.OPENAI].outcomes = [AiUnavailableError()]
    with pytest.raises(AiUnavailableError):
        await describe(h, "image/webp")
    assert h.adapters[ProviderName.OLLAMA].calls == []


async def test_capabilities_are_checked_again() -> None:
    """A provider that lacks a task is refused even if a plan names it."""
    h = harness(route(ProviderName.ANTHROPIC))
    with pytest.raises(CapabilityUnsupportedError):
        await h.gateway.embed(TENANT, ["text"])


async def test_embedding_shape_is_checked() -> None:
    """Vectors must match the text count and the profile dimensions."""
    h = harness(route(dimensions=3))
    h.adapters[ProviderName.OPENAI].outcomes = [[[0.1, 0.2]], [[0.1, 0.2, 0.3]]]
    with pytest.raises(AiProviderError, match="3 dimensions"):
        await h.gateway.embed(TENANT, ["text"])
    result = await h.gateway.embed(TENANT, ["text"])
    assert result.vectors == [[0.1, 0.2, 0.3]]
    assert result.profile == "text-v1"


async def test_generate_and_transcribe_are_accounted() -> None:
    """Text and audio tasks record their own usage."""
    h = harness(route())
    h.adapters[ProviderName.OPENAI].outcomes = ["OK", "unused"]
    reply = await h.gateway.generate(
        TENANT, GenerateRequest("s", [Message("user", "hi")]), purpose="search"
    )
    transcript = await h.gateway.transcribe(TENANT, AudioInput(b"RIFF", "audio/wav"))
    assert reply.generation.text == "OK"
    assert transcript.transcript.segments == []
    assert [(r.task, r.purpose) for r in h.usage.records] == [
        (AiTask.ASSISTANT, "search"),
        (AiTask.TRANSCRIPTION, "indexing"),
    ]


async def test_health_checks_report_each_route() -> None:
    """Checks report success and failure per endpoint without raising."""
    h = harness(route(), route(ProviderName.GEMINI, fallback=True))
    h.adapters[ProviderName.OPENAI].outcomes = ['{"ok": true}']
    h.adapters[ProviderName.GEMINI].outcomes = [AiProviderError("no", code="ai_auth_failed")]
    results = await h.gateway.check(AiTask.VISION, TENANT)
    assert [(r.provider, r.ok, r.error_code) for r in results] == [
        (ProviderName.OPENAI, True, None),
        (ProviderName.GEMINI, False, "ai_auth_failed"),
    ]
    assert {record.purpose for record in h.usage.records} == {HEALTH_PURPOSE}


async def test_instance_checks_record_no_usage() -> None:
    """Without an organization there is nobody to account usage to."""
    h = harness(route())
    h.adapters[ProviderName.OPENAI].outcomes = [[[0.5, 0.5]]]
    [result] = await h.gateway.check(AiTask.EMBEDDING)
    assert result.ok
    assert h.usage.records == []
