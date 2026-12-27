from dataclasses import replace
from uuid import UUID

from pydantic import AnyHttpUrl, BaseModel, ConfigDict, Field, SecretStr
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from framevory.ai.adapters.catalog import CATALOG_TIMEOUT_SECONDS, ModelCatalog
from framevory.ai.errors import AiProviderError, ProviderNotAllowedError
from framevory.ai.gateway import AiGateway
from framevory.ai.instance import (
    POLICY_ID,
    Connection,
    InstanceAi,
    InstanceAiLoader,
    ModelChoice,
    Origin,
    TaskChoice,
    connection_context,
    key_bytes,
    normalize,
)
from framevory.ai.models import AiConnection, AiInstancePolicy, AiTaskChoice
from framevory.ai.ports import Endpoint, ModelInfo
from framevory.ai.registry import PROVIDERS, AiMode, AiTask, ProviderName, provider_allowed
from framevory.audit.models import AuditResult
from framevory.audit.service import AuditEntry, AuditLog
from framevory.common.crypto import SecretBox
from framevory.common.egress import check_endpoint
from framevory.common.errors import ConflictError, InvalidInputError, NotFoundError
from framevory.common.ids import uuid7
from framevory.config.schema import AiPricing

EDITOR_LOCK_KEY = 7_270_007  # arbitrary advisory lock id reserved for AI settings changes


class ConnectionInput(BaseModel):
    """What an admin enters for a connection; the key is write-only."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    name: str | None = Field(default=None, min_length=1, max_length=100)
    base_url: AnyHttpUrl | None = Field(default=None, max_length=2048)
    api_key: SecretStr | None = Field(default=None, max_length=4096)


class ModelInput(BaseModel):
    """A model of a connection."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    connection_id: str = Field(min_length=1, max_length=64)
    model: str = Field(min_length=1, max_length=200)


class TaskInput(ModelInput):
    """What serves a task, with an optional fallback and prices for cost estimates."""

    fallback: ModelInput | None = None
    pricing: AiPricing | None = None


class PolicyInput(BaseModel):
    """Where inference may run and what organizations may choose."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    mode: AiMode
    allow_org_overrides: bool
    org_providers: tuple[ProviderName, ...] = Field(default=(), max_length=len(ProviderName))
    org_endpoints: tuple[AnyHttpUrl, ...] = Field(default=(), max_length=50)


class InstanceAiEditor:
    """Change the AI settings of the instance; nothing is stored before a test succeeds."""

    def __init__(
        self,
        instance: InstanceAiLoader,
        gateway: AiGateway,
        catalog: ModelCatalog,
        box: SecretBox,
        audit: AuditLog,
    ) -> None:
        self._instance = instance
        self._gateway = gateway
        self._catalog = catalog
        self._box = box
        self._audit = audit

    async def models(self, connection_id: str, task: AiTask) -> list[ModelInfo]:
        """Return the models that a connection offers now for a task."""
        instance = await self._instance.load()
        connection = _find(instance, connection_id)
        _permit(instance, connection.provider)
        models = await self._catalog.models(self._endpoint(connection))
        return [model for model in models if model.fits(task)]

    async def add_connection(
        self, db: AsyncSession, actor_id: UUID, provider: ProviderName, value: ConnectionInput
    ) -> str:
        """Connect a hosted provider once, or one more server; return the connection id."""
        instance = await self._begin(db)
        identifier = str(uuid7())
        if PROVIDERS[provider].default_base_url is not None:
            identifier = provider.value
            if identifier in instance.connections:
                raise ConflictError(
                    "This provider is already connected", code="ai_connection_exists"
                )
        connection = Connection(identifier, provider, None, Origin.DATABASE)
        await self._store_connection(db, actor_id, instance, connection, value)
        return identifier

    async def change_connection(
        self, db: AsyncSession, actor_id: UUID, connection_id: str, value: ConnectionInput
    ) -> None:
        """Change a connection; one of the configuration file is replaced by a stored one."""
        instance = await self._begin(db)
        connection = _find(instance, connection_id)
        await self._store_connection(db, actor_id, instance, connection, value)

    async def delete_connection(self, db: AsyncSession, actor_id: UUID, connection_id: str) -> None:
        """Remove a stored connection; the one of the configuration file serves again."""
        instance = await self._begin(db)
        connection = _find(instance, connection_id)
        stored = await db.get(AiConnection, connection_id)
        if stored is None:
            raise ConflictError(
                "This connection is in the configuration file", code="ai_connection_in_file"
            )
        used = any(
            connection_id == item.id for choice in instance.choices() for item in choice.connections
        )
        if used and connection_id not in self._instance.configured:
            raise ConflictError("A task uses this connection", code="ai_connection_in_use")
        await db.delete(stored)
        await self._record(
            db, actor_id, "ai.connection.delete", connection_id, provider=connection.provider
        )

    async def set_task(
        self, db: AsyncSession, actor_id: UUID, task: AiTask, value: TaskInput
    ) -> None:
        """Store what serves a task after each model answered a small request."""
        if task is AiTask.EMBEDDING:
            raise InvalidInputError(
                "The search model is set in the configuration file", code="ai_task_fixed"
            )
        instance = await self._begin(db)
        primary = ModelChoice(_find(instance, value.connection_id), value.model)
        fallback = None
        if value.fallback is not None:
            fallback = ModelChoice(
                _find(instance, value.fallback.connection_id), value.fallback.model
            )
        choice = TaskChoice(
            task, Origin.DATABASE, primary, fallback, self._instance.limits(task), value.pricing
        )
        plan = self._instance.plan(instance.policy.mode, choice)
        for result in await self._gateway.check_plan(plan):
            if not result.ok:
                raise InvalidInputError(
                    f"{result.model}: {result.detail or result.error_code}", code="ai_model_refused"
                )
        stored = await db.get(AiTaskChoice, task.value)
        if stored is None:
            stored = AiTaskChoice(task=task.value)
            db.add(stored)
        stored.connection_id = primary.connection.id
        stored.model = primary.model
        stored.fallback_connection_id = fallback.connection.id if fallback else None
        stored.fallback_model = fallback.model if fallback else None
        pricing = value.pricing
        stored.currency = pricing.currency if pricing else None
        stored.input_price = pricing.input_per_million_tokens if pricing else None
        stored.output_price = pricing.output_per_million_tokens if pricing else None
        stored.updated_by = actor_id
        details = {"provider": primary.connection.provider.value, "model": primary.model}
        if fallback is not None:
            details["fallback_provider"] = fallback.connection.provider.value
            details["fallback_model"] = fallback.model
        await self._record(db, actor_id, "ai.task.set", task.value, **details)
        await db.flush()

    async def delete_task(self, db: AsyncSession, actor_id: UUID, task: AiTask) -> None:
        """Remove a stored choice; the one of the configuration file serves again."""
        await self._begin(db)
        stored = await db.get(AiTaskChoice, task.value)
        if stored is None:
            raise NotFoundError("This task has no stored provider")
        await db.delete(stored)
        await db.flush()
        instance = await self._instance.read(db)
        _check_mode(instance, instance.policy.mode)
        await self._record(db, actor_id, "ai.task.delete", task.value)

    async def set_policy(self, db: AsyncSession, actor_id: UUID, value: PolicyInput) -> None:
        """Store the mode and the organization policy; every provider in use must fit."""
        instance = await self._begin(db)
        for provider in value.org_providers:
            if not provider_allowed(value.mode, provider):
                raise ProviderNotAllowedError(f"{provider} is not allowed in {value.mode} mode")
        _check_mode(instance, value.mode)
        stored = await db.get(AiInstancePolicy, POLICY_ID)
        if stored is None:
            stored = AiInstancePolicy(id=POLICY_ID)
            db.add(stored)
        stored.mode = value.mode
        stored.allow_org_overrides = value.allow_org_overrides
        stored.org_providers = [name.value for name in dict.fromkeys(value.org_providers)]
        stored.org_endpoints = list(
            dict.fromkeys(normalize(str(address)) for address in value.org_endpoints)
        )
        stored.updated_by = actor_id
        await self._record(
            db,
            actor_id,
            "ai.policy.set",
            "instance",
            mode=value.mode,
            allow_org_overrides=str(value.allow_org_overrides).lower(),
            org_providers=",".join(stored.org_providers),
        )
        await db.flush()

    async def delete_policy(self, db: AsyncSession, actor_id: UUID) -> None:
        """Remove the stored policy; the one of the configuration file applies again."""
        await self._begin(db)
        stored = await db.get(AiInstancePolicy, POLICY_ID)
        if stored is None:
            raise NotFoundError("The policy is not stored")
        await db.delete(stored)
        await db.flush()
        instance = await self._instance.read(db)
        _check_mode(instance, instance.policy.mode)
        await self._record(db, actor_id, "ai.policy.delete", "instance")

    async def _begin(self, db: AsyncSession) -> InstanceAi:
        """Refuse changes of locked settings, then serialize the others."""
        if not self._instance.editable:
            raise ConflictError(
                "The configuration file locks the AI settings", code="ai_settings_locked"
            )
        await db.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": EDITOR_LOCK_KEY})
        return await self._instance.read(db)

    async def _store_connection(
        self,
        db: AsyncSession,
        actor_id: UUID,
        instance: InstanceAi,
        current: Connection,
        value: ConnectionInput,
    ) -> None:
        """Test the new address and key of a connection, then store them."""
        _permit(instance, current.provider)
        base_url = await _address(current, value.base_url)
        sealed = self._key(current, base_url, value.api_key)
        await self._test(replace(current, base_url=base_url, sealed_key=sealed, secret_ref=None))
        stored = await db.get(AiConnection, current.id)
        if stored is None:
            stored = AiConnection(id=current.id, provider=current.provider.value)
            db.add(stored)
        stored.name = value.name
        stored.base_url = base_url
        stored.credentials = sealed
        stored.updated_by = actor_id
        await self._record(db, actor_id, "ai.connection.set", current.id, provider=current.provider)
        await db.flush()

    def _key(
        self, current: Connection, base_url: str | None, api_key: SecretStr | None
    ) -> bytes | None:
        """Seal a new key, or keep the stored one while the address stays the same."""
        if api_key is not None:
            return self._box.seal(key_bytes(api_key), context=connection_context(current.id))
        same = base_url == current.base_url
        if same and current.sealed_key is not None:
            return current.sealed_key
        if PROVIDERS[current.provider].requires_key or (same and current.has_key):
            raise InvalidInputError(f"{current.provider} needs an API key", code="api_key_required")
        return None

    async def _test(self, connection: Connection) -> None:
        """Read the model list; a service of the kind Other may have none."""
        try:
            await self._catalog.models(self._endpoint(connection))
        except AiProviderError as exc:
            if connection.provider is ProviderName.OTHER and exc.code == AiProviderError.code:
                return
            raise

    def _endpoint(self, connection: Connection) -> Endpoint:
        """Return the endpoint that lists the models of a connection."""
        return Endpoint(
            provider=connection.provider,
            model="",
            base_url=connection.address,
            api_key=self._instance.api_key(connection),
            timeout_seconds=CATALOG_TIMEOUT_SECONDS,
        )

    async def _record(
        self, db: AsyncSession, actor_id: UUID, action: str, target: str, **details: str
    ) -> None:
        """Audit a change without keys or addresses."""
        await self._audit.record(
            db,
            AuditEntry(
                action=action,
                result=AuditResult.SUCCESS,
                actor_user_id=actor_id,
                target_type="ai_settings",
                target_id=target,
                details=details,
            ),
        )


def _find(instance: InstanceAi, connection_id: str) -> Connection:
    """Return a connection of the instance."""
    connection = instance.connections.get(connection_id)
    if connection is None:
        raise NotFoundError("This AI connection does not exist")
    return connection


def _permit(instance: InstanceAi, provider: ProviderName) -> None:
    """Refuse a provider outside the mode of the instance."""
    if not provider_allowed(instance.policy.mode, provider):
        raise ProviderNotAllowedError(f"{provider} is not allowed in {instance.policy.mode} mode")


def _check_mode(instance: InstanceAi, mode: AiMode) -> None:
    """Refuse a mode that stops a task."""
    for choice in instance.choices():
        for connection in choice.connections:
            if not provider_allowed(mode, connection.provider):
                raise ConflictError(
                    f"{choice.task} uses {connection.provider}, which {mode} mode does not allow",
                    code="ai_mode_in_use",
                )


async def _address(current: Connection, requested: AnyHttpUrl | None) -> str | None:
    """Keep the address of a hosted provider and check the one of a server."""
    entered = normalize(str(requested)) if requested is not None else None
    if PROVIDERS[current.provider].default_base_url is not None:
        if entered not in (None, current.address):
            raise InvalidInputError(
                f"The address of {current.provider} is fixed", code="endpoint_fixed"
            )
        return current.base_url
    if entered is None:
        raise InvalidInputError(
            f"{current.provider} needs an endpoint address", code="endpoint_required"
        )
    await check_endpoint(entered, allow_private=True)
    return entered
