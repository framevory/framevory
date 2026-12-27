from dataclasses import dataclass, field
from uuid import UUID

from pydantic import AnyHttpUrl, BaseModel, ConfigDict, Field, SecretStr
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from framevory.ai.adapters.catalog import CATALOG_TIMEOUT_SECONDS, ModelCatalog
from framevory.ai.errors import AiNotConfiguredError, ProviderNotAllowedError
from framevory.ai.instance import (
    InstanceAi,
    InstanceAiLoader,
    ModelChoice,
    Origin,
    Policy,
    TaskChoice,
    key_bytes,
    normalize,
)
from framevory.ai.models import AiOverride, ConfiguredBy
from framevory.ai.plans import Route, TaskLimits, TaskPlan
from framevory.ai.ports import Endpoint, ModelInfo
from framevory.ai.registry import (
    PROVIDERS,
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
from framevory.config.schema import AiPricing
from framevory.db.context import set_request_context
from framevory.orgs.access import OrgAccess
from framevory.orgs.models import Role

OVERRIDABLE_TASKS = (AiTask.VISION, AiTask.ASSISTANT, AiTask.TRANSCRIPTION)


class AccountInput(BaseModel):
    """An organization's account or server at a provider; the key is write-only."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    provider: ProviderName
    base_url: AnyHttpUrl | None = None
    api_key: SecretStr | None = Field(default=None, max_length=4096)


class OverrideInput(AccountInput):
    """An organization's provider choice for one task."""

    model: str = Field(min_length=1, max_length=200)


@dataclass(frozen=True)
class EndpointView:
    """A provider endpoint without its credentials."""

    provider: ProviderName
    model: str
    base_url: str | None
    has_key: bool
    connection_id: str | None = None


@dataclass(frozen=True)
class InstanceTaskView:
    """An instance default task as the instance admin sees it."""

    task: AiTask
    origin: Origin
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


def _credentials_context(tenant_id: UUID, task: AiTask) -> bytes:
    """Bind a sealed key to its organization and task."""
    return f"ai-override:{tenant_id}:{task}".encode()


class AiSettingsService:
    """Instance AI defaults, organization overrides and the plan for each request."""

    def __init__(
        self,
        instance: InstanceAiLoader,
        catalog: ModelCatalog,
        box: SecretBox,
        session_factory: async_sessionmaker[AsyncSession],
        audit: AuditLog,
    ) -> None:
        self._instance = instance
        self._catalog = catalog
        self._box = box
        self._session_factory = session_factory
        self._audit = audit

    async def instance_tasks(self, db: AsyncSession | None = None) -> list[InstanceTaskView]:
        """Describe the instance defaults without secrets."""
        instance = await (self._instance.load() if db is None else self._instance.read(db))
        return task_views(instance)

    async def org_tasks(self, db: AsyncSession, access: OrgAccess) -> list[OrgTaskView]:
        """Describe each task for an organization; admins only."""
        access.require(Role.ADMIN)
        instance = await self._instance.read(db)
        overrides = {
            row.task: row
            for row in await db.scalars(
                select(AiOverride).where(AiOverride.tenant_id == access.tenant_id)
            )
        }
        views = []
        for task in AiTask:
            choice = instance.tasks.get(task)
            override = overrides.get(task)
            providers = allowed_providers(instance.policy, task)
            views.append(
                OrgTaskView(
                    task=task,
                    instance=_endpoint_view(choice.primary) if choice else None,
                    override=EndpointView(
                        ProviderName(override.provider),
                        override.model,
                        override.base_url,
                        override.credentials is not None,
                    )
                    if override
                    else None,
                    override_allowed=bool(providers),
                    override_blocked=override is not None
                    and not _permitted(instance.policy, override),
                    providers=providers,
                )
            )
        return views

    async def policy(self, db: AsyncSession) -> Policy:
        """Return where inference may run and what organizations may choose."""
        return (await self._instance.read(db)).policy

    async def models(
        self, db: AsyncSession, access: OrgAccess, task: AiTask, value: AccountInput
    ) -> list[ModelInfo]:
        """Return the models that an organization account offers now for a task; admins only."""
        access.require(Role.ADMIN)
        base_url = await self._checked_address(db, access, task, value)
        existing = await db.get(AiOverride, (access.tenant_id, task))
        sealed = self._override_credentials(access.tenant_id, task, value, existing, base_url)
        endpoint = Endpoint(
            provider=value.provider,
            model="",
            base_url=base_url or _public_address(value.provider),
            api_key=self._open(sealed, access.tenant_id, task),
            timeout_seconds=CATALOG_TIMEOUT_SECONDS,
        )
        return [model for model in await self._catalog.models(endpoint) if model.fits(task)]

    async def set_override(
        self, db: AsyncSession, access: OrgAccess, task: AiTask, value: OverrideInput
    ) -> None:
        """Store an organization's provider for a task inside the instance policy; admins only."""
        access.require(Role.ADMIN)
        base_url = await self._checked_address(db, access, task, value)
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
        instance = await self._instance.load()
        if tenant_id is not None and task in OVERRIDABLE_TASKS:
            override = await self._load_override(tenant_id, task)
            if override is not None:
                limits = self._instance.limits(task)
                route = self._override_route(instance.policy, override, limits)
                return TaskPlan(task, instance.policy.mode, limits, (route,))
        choice = instance.tasks.get(task)
        if choice is None:
            raise AiNotConfiguredError(f"No provider is configured for {task}")
        return self._instance.plan(instance.policy.mode, choice)

    async def plan_profile(self, profile: str) -> TaskPlan:
        """Return the routes of the embedding configuration with this profile name."""
        instance = await self._instance.load()
        for choice in instance.profiles:
            if choice.profile == profile:
                return self._instance.plan(instance.policy.mode, choice)
        raise AiNotConfiguredError(f"No embedding provider is configured for profile {profile}")

    def _override_route(self, policy: Policy, override: AiOverride, limits: TaskLimits) -> Route:
        """Build a route from a permitted organization override."""
        if not _permitted(policy, override):
            raise ProviderNotAllowedError(
                f"The organization provider for {override.task} is no longer allowed; "
                "an organization admin must change or remove it"
            )
        provider = ProviderName(override.provider)
        return Route(
            Endpoint(
                provider=provider,
                model=override.model,
                base_url=override.base_url or _public_address(provider),
                api_key=self._open(override.credentials, override.tenant_id, AiTask(override.task)),
                timeout_seconds=limits.timeout_seconds,
                max_output_tokens=limits.max_output_tokens,
            ),
            ConfiguredBy.ORGANIZATION,
            f"org:{override.tenant_id}:{override.task}",
        )

    def _open(self, sealed: bytes | None, tenant_id: UUID, task: AiTask) -> str | None:
        """Open the key of an organization."""
        if sealed is None:
            return None
        try:
            return self._box.open(sealed, context=_credentials_context(tenant_id, task)).decode()
        except SecretBoxError as exc:
            raise AiNotConfiguredError(
                "The organization provider key cannot be read; enter it again"
            ) from exc

    async def _load_override(self, tenant_id: UUID, task: AiTask) -> AiOverride | None:
        """Read an organization's override in a short transaction of its own."""
        async with self._session_factory() as db, db.begin():
            await set_request_context(db, tenant_id=tenant_id)
            return await db.get(AiOverride, (tenant_id, task))

    async def _checked_address(
        self, db: AsyncSession, access: OrgAccess, task: AiTask, value: AccountInput
    ) -> str | None:
        """Accept only providers and addresses that the instance admin approved."""
        policy = (await self._instance.read(db)).policy
        if value.provider not in allowed_providers(policy, task):
            await self._deny(access, task, value.provider)
            raise ProviderNotAllowedError(
                f"The instance policy does not let organizations use {value.provider} for {task}"
            )
        if value.base_url is None:
            if PROVIDERS[value.provider].default_base_url is None:
                raise InvalidInputError(
                    f"{value.provider} needs an endpoint address", code="endpoint_required"
                )
            return None
        base_url = normalize(str(value.base_url))
        if base_url not in policy.org_endpoints:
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
        value: AccountInput,
        existing: AiOverride | None,
        base_url: str | None,
    ) -> bytes | None:
        """Seal a new key, or keep the stored one when the provider and address stay the same."""
        if value.api_key is not None:
            return self._box.seal(
                key_bytes(value.api_key), context=_credentials_context(tenant_id, task)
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


def task_views(instance: InstanceAi) -> list[InstanceTaskView]:
    """Describe what serves each task of the instance without secrets."""
    return [
        _task_view(choice) for task in AiTask if (choice := instance.tasks.get(task)) is not None
    ]


def allowed_providers(policy: Policy, task: AiTask) -> tuple[ProviderName, ...]:
    """Return the providers an organization may choose for a task."""
    if not policy.allow_org_overrides or task not in OVERRIDABLE_TASKS:
        return ()
    return tuple(
        provider
        for provider in policy.org_providers
        if provider_allowed(policy.mode, provider) and provider_supports(provider, task)
    )


def _permitted(policy: Policy, override: AiOverride) -> bool:
    """Check a stored override against the current instance policy."""
    provider = ProviderName(override.provider)
    if provider not in allowed_providers(policy, AiTask(override.task)):
        return False
    if override.base_url is None:
        return PROVIDERS[provider].default_base_url is not None
    return normalize(override.base_url) in policy.org_endpoints


def _public_address(provider: ProviderName) -> str:
    """Return the public address of a hosted provider."""
    address = PROVIDERS[provider].default_base_url
    if address is None:
        raise AiNotConfiguredError(f"{provider} needs an endpoint address")
    return address


def _task_view(choice: TaskChoice) -> InstanceTaskView:
    """Describe what serves one task."""
    return InstanceTaskView(
        task=choice.task,
        origin=choice.origin,
        endpoint=_endpoint_view(choice.primary),
        limits=choice.limits,
        fallback=_endpoint_view(choice.fallback) if choice.fallback else None,
        pricing=choice.pricing,
        profile=choice.profile,
        dimensions=choice.dimensions,
    )


def _endpoint_view(choice: ModelChoice) -> EndpointView:
    """Describe a model of a connection without its key."""
    connection = choice.connection
    return EndpointView(
        connection.provider,
        choice.model,
        connection.base_url,
        connection.has_key,
        connection.id,
    )
