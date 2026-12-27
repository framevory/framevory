from datetime import date, datetime
from decimal import Decimal

from pydantic import AnyHttpUrl, Field, SecretStr

from framevory.ai.instance import Origin
from framevory.ai.models import ConfiguredBy
from framevory.ai.registry import AiMode, AiTask, ProviderName
from framevory_api.schemas import ApiModel


class EndpointOut(ApiModel):
    """A provider endpoint; keys are never returned, only whether one is set."""

    provider: ProviderName
    model: str
    base_url: str | None
    has_key: bool


class InstanceEndpointOut(EndpointOut):
    """An endpoint of the instance with the connection that it uses."""

    connection_id: str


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
    """The instance default for one task and where it comes from."""

    task: AiTask
    origin: Origin
    endpoint: InstanceEndpointOut
    limits: TaskLimitsOut
    fallback: InstanceEndpointOut | None
    pricing: PricingOut | None
    profile: str | None
    dimensions: int | None


class ProviderOut(ApiModel):
    """What Framevory can do with a provider; hosted ones have a fixed address."""

    provider: ProviderName
    tasks: list[AiTask]
    default_base_url: str | None
    requires_key: bool
    self_hosted: bool


class ConnectionOut(ApiModel):
    """An account or a server of a provider; in_config tells that the file has it too."""

    id: str
    provider: ProviderName
    name: str | None
    base_url: str
    has_key: bool
    origin: Origin
    in_config: bool
    tasks: list[AiTask]


class ConnectionChangeIn(ApiModel):
    """The name, address and key of a connection; leave api_key out to keep the stored key."""

    name: str | None = Field(default=None, min_length=1, max_length=100)
    base_url: AnyHttpUrl | None = Field(default=None, max_length=2048)
    api_key: SecretStr | None = Field(default=None, min_length=1, max_length=4096)


class ConnectionIn(ConnectionChangeIn):
    """A new connection to a provider."""

    provider: ProviderName


class ModelRefIn(ApiModel):
    """A model of a connection."""

    connection_id: str = Field(min_length=1, max_length=64)
    model: str = Field(min_length=1, max_length=200)


class PricingIn(ApiModel):
    """Prices that turn token counts into estimated costs."""

    currency: str = Field(pattern=r"^[A-Z]{3}$")
    input_per_million_tokens: Decimal = Field(ge=0, max_digits=12, decimal_places=6)
    output_per_million_tokens: Decimal = Field(ge=0, max_digits=12, decimal_places=6)


class InstanceTaskIn(ModelRefIn):
    """What serves a task of the instance."""

    fallback: ModelRefIn | None = None
    pricing: PricingIn | None = None


class AiPolicyIn(ApiModel):
    """Where inference may run and what organizations may choose."""

    mode: AiMode
    allow_org_overrides: bool
    org_providers: list[ProviderName] = Field(default_factory=list, max_length=len(ProviderName))
    org_endpoints: list[AnyHttpUrl] = Field(default_factory=list, max_length=50)


class ModelOut(ApiModel):
    """A model that a provider offers now."""

    id: str
    name: str | None


class ModelsOut(ApiModel):
    """The models of a provider for one task, the newest first when the provider gives dates."""

    models: list[ModelOut]


class InstanceAiOut(ApiModel):
    """The AI settings of the instance; stored settings replace the configuration file."""

    editable: bool
    mode: AiMode
    policy_origin: Origin
    providers: list[ProviderOut]
    connections: list[ConnectionOut]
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


class AccountIn(ApiModel):
    """An organization account at a provider; leave api_key out to use the stored key."""

    provider: ProviderName
    base_url: AnyHttpUrl | None = Field(default=None, max_length=2048)
    api_key: SecretStr | None = Field(default=None, min_length=1, max_length=4096)


class OverrideIn(AccountIn):
    """An organization provider for one task; leave api_key out to keep the stored key."""

    model: str = Field(min_length=1, max_length=200)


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
