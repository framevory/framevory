from dataclasses import dataclass, field
from uuid import UUID

from pydantic import AnyHttpUrl, BaseModel, ConfigDict, Field, SecretStr
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from framevory.ai.errors import AiNotConfiguredError, ProviderNotAllowedError
from framevory.ai.models import AiOverride, ConfiguredBy
from framevory.ai.ports import Endpoint
from framevory.ai.registry import (
    PROVIDERS,
    AiMode,
    AiTask,
    ProviderName,
    provider_allowed,
    provider_supports,
)
from framevory.audit.models import AuditResult
from framevory.audit.service import AuditEntry, AuditLog
from framevory.common.crypto import SecretBox, SecretBoxError
from framevory.common.egress import check_endpoint
from framevory.common.errors import InvalidInputError, NotFoundError
from framevory.config.schema import (
    AiConfig,
    AiEndpointConfig,
    AiPricing,
    AiTaskConfig,
    EmbeddingTaskConfig,
)
from framevory.config.secrets import SecretNotFoundError, SecretResolver
from framevory.db.context import set_request_context
from framevory.orgs.access import OrgAccess
from framevory.orgs.models import Role

OVERRIDABLE_TASKS = (AiTask.VISION, AiTask.ASSISTANT, AiTask.TRANSCRIPTION)


@dataclass(frozen=True)
class TaskLimits:
    """Limits that apply to every request of a task."""

    timeout_seconds: float = 60.0
    max_retries: int = 2
    requests_per_minute: int | None = None
    max_input_bytes: int = 20 * 1024**2
    max_output_tokens: int = 1024

    @classmethod
    def of(cls, settings: AiTaskConfig | None) -> "TaskLimits":
        """Return the limits of a configured task, or the defaults."""
        if settings is None:
            return cls()
        return cls(
            float(settings.timeout_seconds),
            settings.max_retries,
            settings.requests_per_minute,
            settings.max_input_bytes,
            settings.max_output_tokens,
        )


@dataclass(frozen=True)
class Route:
    """One endpoint that may serve a task, with its accounting data."""

    endpoint: Endpoint
    configured_by: ConfiguredBy
    rate_scope: str
    pricing: AiPricing | None = None
    fallback: bool = False


@dataclass(frozen=True)
class TaskPlan:
    """Where requests of one task go: the primary route, then an optional fallback."""

    task: AiTask
    limits: TaskLimits
    routes: tuple[Route, ...]
    profile: str | None = None


class OverrideInput(BaseModel):
    """An organization's provider choice for one task; the key is write-only."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    provider: ProviderName
    model: str = Field(min_length=1, max_length=200)
    base_url: AnyHttpUrl | None = None
    api_key: SecretStr | None = Field(default=None, max_length=4096)


@dataclass(frozen=True)
class EndpointView:
    """A provider endpoint without its credentials."""

    provider: ProviderName
    model: str
    base_url: str | None
    has_key: bool


@dataclass(frozen=True)
class InstanceTaskView:
    """An instance default task as the instance admin sees it."""

    task: AiTask
    endpoint: EndpointView
    limits: TaskLimits
    fallback: EndpointView | None
    pricing: AiPricing | None
    profile: str | None = None
    dimensions: int | None = None


@dataclass(frozen=True)
class OrgTaskView:
    """What serves one task for an organization and what its admins may change."""

    task: AiTask
    instance: EndpointView | None
    override: EndpointView | None
    override_allowed: bool
    override_blocked: bool
    providers: tuple[ProviderName, ...] = field(default=())


def _normalize(url: str) -> str:
    """Compare endpoint addresses without a trailing slash."""
    return url.rstrip("/")


def _credentials_context(tenant_id: UUID, task: AiTask) -> bytes:
    """Bind a sealed key to its organization and task."""
    return f"ai-override:{tenant_id}:{task}".encode()


class AiSettingsService:
    """Instance AI defaults, organization overrides and the plan for each request."""

    def __init__(
        self,
        config: AiConfig,
        secrets: SecretResolver,
        box: SecretBox,
        session_factory: async_sessionmaker[AsyncSession],
        audit: AuditLog,
    ) -> None:
        self._config = config
        self._secrets = secrets
        self._box = box
        self._session_factory = session_factory
        self._audit = audit

    @property
    def mode(self) -> AiMode:
        """Return where inference may run."""
        return self._config.mode

    @property
    def config(self) -> AiConfig:
        """Return the instance AI configuration."""
        return self._config

    def instance_tasks(self) -> list[InstanceTaskView]:
        """Describe the configured instance defaults without secrets."""
        views = []
        for task in AiTask:
            settings = self._config.tasks.get(task)
            if settings is None:
                continue
            embedding = settings if isinstance(settings, EmbeddingTaskConfig) else None
            views.append(
                InstanceTaskView(
                    task=task,
                    endpoint=self._endpoint_view(settings),
                    limits=TaskLimits.of(settings),
                    fallback=self._endpoint_view(settings.fallback) if settings.fallback else None,
                    pricing=settings.pricing,
                    profile=embedding.profile if embedding else None,
                    dimensions=embedding.dimensions if embedding else None,
                )
            )
        return views

    def allowed_providers(self, task: AiTask) -> tuple[ProviderName, ...]:
        """Return the providers an organization may choose for a task."""
        if not self._config.allow_org_overrides or task not in OVERRIDABLE_TASKS:
            return ()
        return tuple(
            provider
            for provider in self._config.org_providers
            if provider_allowed(self.mode, provider) and provider_supports(provider, task)
        )

    def allowed_endpoints(self) -> list[str]:
        """Return the addresses that organization overrides may use."""
        return [_normalize(str(url)) for url in self._config.org_endpoints]

    async def org_tasks(self, db: AsyncSession, access: OrgAccess) -> list[OrgTaskView]:
        """Describe each task for an organization; admins only."""
        access.require(Role.ADMIN)
        overrides = {
            row.task: row
            for row in await db.scalars(
                select(AiOverride).where(AiOverride.tenant_id == access.tenant_id)
            )
        }
        views = []
        for task in AiTask:
            settings = self._config.tasks.get(task)
            override = overrides.get(task)
            providers = self.allowed_providers(task)
            views.append(
                OrgTaskView(
                    task=task,
                    instance=self._endpoint_view(settings) if settings else None,
                    override=EndpointView(
                        ProviderName(override.provider),
                        override.model,
                        override.base_url,
                        override.credentials is not None,
                    )
                    if override
                    else None,
                    override_allowed=bool(providers),
                    override_blocked=override is not None and not self._permitted(override),
                    providers=providers,
                )
            )
        return views

    async def set_override(
        self, db: AsyncSession, access: OrgAccess, task: AiTask, value: OverrideInput
    ) -> None:
        """Store an organization's provider for a task inside the instance policy; admins only."""
        access.require(Role.ADMIN)
        if value.provider not in self.allowed_providers(task):
            await self._deny(access, task, value.provider)
            raise ProviderNotAllowedError(
                f"The instance policy does not let organizations use {value.provider} for {task}"
            )
        base_url = await self._override_base_url(value)
        existing = await db.get(AiOverride, (access.tenant_id, task))
        credentials = self._override_credentials(access.tenant_id, task, value, existing, base_url)
        if existing is None:
            existing = AiOverride(tenant_id=access.tenant_id, task=task)
            db.add(existing)
        existing.provider = value.provider
        existing.model = value.model
        existing.base_url = base_url
        existing.credentials = credentials
        existing.updated_by = access.user_id
        await self._audit.record(
            db,
            AuditEntry(
                action="ai.override.set",
                result=AuditResult.SUCCESS,
                tenant_id=access.tenant_id,
                actor_user_id=access.user_id,
                target_type="ai_task",
                target_id=task,
                details={"provider": value.provider, "model": value.model},
            ),
        )

    async def delete_override(self, db: AsyncSession, access: OrgAccess, task: AiTask) -> None:
        """Return a task to the instance default; admins only."""
        access.require(Role.ADMIN)
        existing = await db.get(AiOverride, (access.tenant_id, task))
        if existing is None:
            raise NotFoundError("This task has no organization provider")
        await db.delete(existing)
        await self._audit.record(
            db,
            AuditEntry(
                action="ai.override.delete",
                result=AuditResult.SUCCESS,
                tenant_id=access.tenant_id,
                actor_user_id=access.user_id,
                target_type="ai_task",
                target_id=task,
            ),
        )

    async def plan(self, tenant_id: UUID | None, task: AiTask) -> TaskPlan:
        """Return the routes for a task; an organization override replaces the default."""
        settings = self._config.tasks.get(task)
        limits = TaskLimits.of(settings)
        if tenant_id is not None and task in OVERRIDABLE_TASKS:
            override = await self._load_override(tenant_id, task)
            if override is not None:
                return TaskPlan(task, limits, (self._override_route(override, limits),))
        if settings is None:
            raise AiNotConfiguredError(f"No provider is configured for {task}")
        return self._instance_plan(task, settings)

    async def plan_profile(self, profile: str) -> TaskPlan:
        """Return the routes of the embedding configuration with this profile name."""
        for settings in self._config.embedding_profiles():
            if settings.profile == profile:
                return self._instance_plan(AiTask.EMBEDDING, settings)
        raise AiNotConfiguredError(f"No embedding provider is configured for profile {profile}")

    def _instance_plan(self, task: AiTask, settings: AiTaskConfig) -> TaskPlan:
        """Build the primary and fallback routes of an instance task configuration."""
        limits = TaskLimits.of(settings)
        routes = [self._instance_route(task, settings, settings, limits, fallback=False)]
        if settings.fallback is not None:
            routes.append(
                self._instance_route(task, settings.fallback, settings, limits, fallback=True)
            )
        profile = settings.profile if isinstance(settings, EmbeddingTaskConfig) else None
        return TaskPlan(task, limits, tuple(routes), profile)

    def _instance_route(
        self,
        task: AiTask,
        endpoint: AiEndpointConfig,
        settings: AiTaskConfig,
        limits: TaskLimits,
        *,
        fallback: bool,
    ) -> Route:
        """Build a route from the instance configuration."""
        api_key = None
        if endpoint.secret_ref is not None:
            try:
                api_key = self._secrets.resolve(endpoint.secret_ref).get_secret_value()
            except SecretNotFoundError as exc:
                raise AiNotConfiguredError(
                    f"The secret {endpoint.secret_ref} for {task} is missing"
                ) from exc
        dimensions = settings.dimensions if isinstance(settings, EmbeddingTaskConfig) else None
        return Route(
            Endpoint(
                provider=endpoint.provider,
                model=endpoint.model,
                base_url=self._base_url(endpoint.provider, endpoint.base_url),
                api_key=api_key,
                timeout_seconds=limits.timeout_seconds,
                max_output_tokens=limits.max_output_tokens,
                dimensions=dimensions,
            ),
            ConfiguredBy.INSTANCE,
            f"instance:{task}:{'fallback' if fallback else 'primary'}",
            pricing=None if fallback else settings.pricing,
            fallback=fallback,
        )

    def _override_route(self, override: AiOverride, limits: TaskLimits) -> Route:
        """Build a route from a permitted organization override."""
        if not self._permitted(override):
            raise ProviderNotAllowedError(
                f"The organization provider for {override.task} is no longer allowed; "
                "an organization admin must change or remove it"
            )
        provider = ProviderName(override.provider)
        api_key = None
        if override.credentials is not None:
            try:
                api_key = self._box.open(
                    override.credentials,
                    context=_credentials_context(override.tenant_id, AiTask(override.task)),
                ).decode()
            except SecretBoxError as exc:
                raise AiNotConfiguredError(
                    "The organization provider key cannot be read; enter it again"
                ) from exc
        return Route(
            Endpoint(
                provider=provider,
                model=override.model,
                base_url=override.base_url or self._base_url(provider, None),
                api_key=api_key,
                timeout_seconds=limits.timeout_seconds,
                max_output_tokens=limits.max_output_tokens,
            ),
            ConfiguredBy.ORGANIZATION,
            f"org:{override.tenant_id}:{override.task}",
        )

    def _permitted(self, override: AiOverride) -> bool:
        """Check a stored override against the current instance policy."""
        provider = ProviderName(override.provider)
        if provider not in self.allowed_providers(AiTask(override.task)):
            return False
        if override.base_url is None:
            return PROVIDERS[provider].default_base_url is not None
        return _normalize(override.base_url) in self.allowed_endpoints()

    async def _load_override(self, tenant_id: UUID, task: AiTask) -> AiOverride | None:
        """Read an organization's override in a short transaction of its own."""
        async with self._session_factory() as db, db.begin():
            await set_request_context(db, tenant_id=tenant_id)
            return await db.get(AiOverride, (tenant_id, task))

    async def _override_base_url(self, value: OverrideInput) -> str | None:
        """Accept only addresses that the instance admin approved for organizations."""
        info = PROVIDERS[value.provider]
        if value.base_url is None:
            if info.default_base_url is None:
                raise InvalidInputError(
                    f"{value.provider} needs an endpoint address", code="endpoint_required"
                )
            return None
        base_url = _normalize(str(value.base_url))
        if base_url not in self.allowed_endpoints():
            raise ProviderNotAllowedError(
                "This endpoint is not in the list that the instance admin approved",
                code="endpoint_not_approved",
            )
        await check_endpoint(base_url, allow_private=True)
        return base_url

    def _override_credentials(
        self,
        tenant_id: UUID,
        task: AiTask,
        value: OverrideInput,
        existing: AiOverride | None,
        base_url: str | None,
    ) -> bytes | None:
        """Seal a new key, or keep the stored one when the provider and address stay the same."""
        if value.api_key is not None:
            return self._box.seal(
                value.api_key.get_secret_value().encode(),
                context=_credentials_context(tenant_id, task),
            )
        unchanged = (
            existing is not None
            and existing.provider == value.provider
            and existing.base_url == base_url
        )
        credentials = existing.credentials if existing is not None and unchanged else None
        if credentials is None and PROVIDERS[value.provider].requires_key:
            raise InvalidInputError(f"{value.provider} needs an API key", code="api_key_required")
        return credentials

    async def _deny(self, access: OrgAccess, task: AiTask, provider: ProviderName) -> None:
        """Record a refused override attempt."""
        await self._audit.record_now(
            AuditEntry(
                action="ai.override.set",
                result=AuditResult.DENIED,
                tenant_id=access.tenant_id,
                actor_user_id=access.user_id,
                target_type="ai_task",
                target_id=task,
                details={"provider": provider},
            )
        )

    def _endpoint_view(self, endpoint: AiEndpointConfig) -> EndpointView:
        """Describe an instance endpoint without its secret."""
        return EndpointView(
            endpoint.provider,
            endpoint.model,
            str(endpoint.base_url) if endpoint.base_url else None,
            endpoint.secret_ref is not None,
        )

    @staticmethod
    def _base_url(provider: ProviderName, configured: AnyHttpUrl | None) -> str:
        """Return the configured address or the provider's public one."""
        if configured is not None:
            return _normalize(str(configured))
        default = PROVIDERS[provider].default_base_url
        if default is None:
            raise AiNotConfiguredError(f"{provider} needs an endpoint address")
        return default
