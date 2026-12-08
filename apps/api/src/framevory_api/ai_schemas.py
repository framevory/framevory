from datetime import date, datetime
from decimal import Decimal

from pydantic import AnyHttpUrl, Field, SecretStr

from framevory.ai.models import ConfiguredBy
from framevory.ai.registry import AiMode, AiTask, ProviderName
from framevory_api.schemas import ApiModel


class EndpointOut(ApiModel):
    """A provider endpoint; keys are never returned, only whether one is set."""

    provider: ProviderName
    model: str
    base_url: str | None
    has_key: bool


class TaskLimitsOut(ApiModel):
    """Limits that apply to every request of a task."""

    timeout_seconds: float
    max_retries: int
    requests_per_minute: int | None
    max_input_bytes: int
    max_output_tokens: int


class PricingOut(ApiModel):
    """Operator prices used for cost estimates."""

    currency: str
    input_per_million_tokens: Decimal
    output_per_million_tokens: Decimal


class InstanceTaskOut(ApiModel):
    """The instance default for one task."""

    task: AiTask
    endpoint: EndpointOut
    limits: TaskLimitsOut
    fallback: EndpointOut | None
    pricing: PricingOut | None
    profile: str | None
    dimensions: int | None


class InstanceAiOut(ApiModel):
    """The instance AI configuration, read from the configuration file."""

    mode: AiMode
    tasks: list[InstanceTaskOut]
    allow_org_overrides: bool
    org_providers: list[ProviderName]
    org_endpoints: list[str]


class HealthResultOut(ApiModel):
    """The outcome of a small test request to one endpoint."""

    task: AiTask
    provider: ProviderName
    model: str
    configured_by: ConfiguredBy
    fallback: bool
    ok: bool
    latency_ms: int
    error_code: str | None
    detail: str | None


class OrgTaskOut(ApiModel):
    """What serves one task for the organization and what its admins may change."""

    task: AiTask
    instance: EndpointOut | None
    override: EndpointOut | None
    override_allowed: bool
    override_blocked: bool
    providers: list[ProviderName]


class OrgAiOut(ApiModel):
    """The organization's AI settings inside the instance policy."""

    mode: AiMode
    tasks: list[OrgTaskOut]
    endpoints: list[str]


class OverrideIn(ApiModel):
    """An organization provider for one task; leave api_key out to keep the stored key."""

    provider: ProviderName
    model: str = Field(min_length=1, max_length=200)
    base_url: AnyHttpUrl | None = None
    api_key: SecretStr | None = Field(default=None, min_length=1, max_length=4096)


class UsageTotalOut(ApiModel):
    """Usage of one task, provider and model over the period."""

    task: AiTask
    provider: ProviderName
    model: str
    configured_by: ConfiguredBy
    requests: int
    failures: int
    input_tokens: int
    output_tokens: int
    audio_ms: int
    estimated_cost: Decimal | None
    currency: str | None


class DailyUsageOut(ApiModel):
    """Requests and tokens of one UTC day."""

    day: date
    requests: int
    failures: int
    input_tokens: int
    output_tokens: int


class UsageOut(ApiModel):
    """The organization's AI usage since a time."""

    since: datetime
    totals: list[UsageTotalOut]
    daily: list[DailyUsageOut]
