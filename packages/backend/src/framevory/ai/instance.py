import hashlib
from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from enum import StrEnum

from pydantic import SecretStr
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from framevory.ai.errors import AiNotConfiguredError
from framevory.ai.models import AiConnection, AiInstancePolicy, AiTaskChoice, ConfiguredBy
from framevory.ai.plans import Route, TaskLimits, TaskPlan
from framevory.ai.ports import Endpoint
from framevory.ai.registry import PROVIDERS, AiMode, AiTask, ProviderName
from framevory.common.crypto import SecretBox, SecretBoxError
from framevory.common.errors import InvalidInputError
from framevory.config.schema import (
    AiConfig,
    AiEndpointConfig,
    AiPricing,
    AiTaskConfig,
    EmbeddingTaskConfig,
)
from framevory.config.secrets import SecretNotFoundError, SecretResolver

POLICY_ID = 1


class Origin(StrEnum):
    """Where an instance setting comes from."""

    CONFIG = "config"
    DATABASE = "database"


@dataclass(frozen=True)
class Connection:
    """An account or a server of one provider; the key is sealed or in a secret file."""

    id: str
    provider: ProviderName
    base_url: str | None
    origin: Origin
    name: str | None = None
    secret_ref: str | None = None
    sealed_key: bytes | None = field(default=None, repr=False)

    @property
    def has_key(self) -> bool:
        """Return whether requests carry a key."""
        return self.sealed_key is not None or self.secret_ref is not None

    @property
    def address(self) -> str:
        """Return the entered address or the public one of the provider."""
        address = self.base_url or PROVIDERS[self.provider].default_base_url
        if address is None:
            raise AiNotConfiguredError(f"{self.provider} needs an endpoint address")
        return address


@dataclass(frozen=True)
class ModelChoice:
    """A model of a connection."""

    connection: Connection
    model: str


@dataclass(frozen=True)
class TaskChoice:
    """What serves one task of the instance."""

    task: AiTask
    origin: Origin
    primary: ModelChoice
    fallback: ModelChoice | None = None
    limits: TaskLimits = field(default_factory=TaskLimits)
    pricing: AiPricing | None = None
    profile: str | None = None
    dimensions: int | None = None

    @property
    def connections(self) -> tuple[Connection, ...]:
        """Return the connections that the task uses."""
        choices = (self.primary, self.fallback)
        return tuple(choice.connection for choice in choices if choice is not None)


@dataclass(frozen=True)
class Policy:
    """Where inference may run and what organizations may choose."""

    mode: AiMode
    allow_org_overrides: bool
    org_providers: tuple[ProviderName, ...]
    org_endpoints: tuple[str, ...]
    origin: Origin


@dataclass(frozen=True)
class InstanceAi:
    """The AI settings of the instance at one moment."""

    policy: Policy
    connections: Mapping[str, Connection]
    tasks: Mapping[AiTask, TaskChoice]
    profiles: tuple[TaskChoice, ...]

    def choices(self) -> Iterator[TaskChoice]:
        """Return every choice that can send requests, embedding candidates included."""
        yield from (choice for task, choice in self.tasks.items() if task is not AiTask.EMBEDDING)
        yield from self.profiles


class InstanceAiLoader:
    """Read the instance settings: what admins stored replaces the configuration file."""

    def __init__(
        self,
        config: AiConfig,
        secrets: SecretResolver,
        box: SecretBox,
        session_factory: async_sessionmaker[AsyncSession],
    ) -> None:
        self._config = config
        self._secrets = secrets
        self._box = box
        self._session_factory = session_factory
        self.editable = config.editable
        self.configured = {item.id: item for item in reversed(list(_configured(config)))}

    def limits(self, task: AiTask) -> TaskLimits:
        """Return the limits of a task, which only the configuration file sets."""
        return TaskLimits.of(self._config.tasks.get(task))

    async def load(self) -> InstanceAi:
        """Read the current settings in a session of its own."""
        if not self.editable:
            return self._merge([], [], None)
        async with self._session_factory() as db:
            return await self.read(db)

    async def read(self, db: AsyncSession) -> InstanceAi:
        """Read the settings as this transaction sees them."""
        if not self.editable:
            return self._merge([], [], None)
        connections = (await db.scalars(select(AiConnection).order_by(AiConnection.id))).all()
        choices = (await db.scalars(select(AiTaskChoice))).all()
        policy = await db.get(AiInstancePolicy, POLICY_ID)
        return self._merge(connections, choices, policy)

    def plan(self, mode: AiMode, choice: TaskChoice) -> TaskPlan:
        """Return the routes of a choice with their keys."""
        routes = [self._route(choice, choice.primary, fallback=False)]
        if choice.fallback is not None:
            routes.append(self._route(choice, choice.fallback, fallback=True))
        return TaskPlan(choice.task, mode, choice.limits, tuple(routes), choice.profile)

    def api_key(self, connection: Connection) -> str | None:
        """Open the stored key of a connection or read its secret file."""
        if connection.sealed_key is not None:
            context = connection_context(connection.id)
            try:
                return self._box.open(connection.sealed_key, context=context).decode()
            except SecretBoxError as exc:
                raise AiNotConfiguredError(
                    f"The key of {connection.provider} cannot be read; enter it again"
                ) from exc
        if connection.secret_ref is None:
            return None
        try:
            return self._secrets.resolve(connection.secret_ref).get_secret_value()
        except SecretNotFoundError as exc:
            raise AiNotConfiguredError(
                f"The secret {connection.secret_ref} for {connection.provider} is missing"
            ) from exc

    def _route(self, choice: TaskChoice, model: ModelChoice, *, fallback: bool) -> Route:
        """Build one route of an instance task."""
        return Route(
            Endpoint(
                provider=model.connection.provider,
                model=model.model,
                base_url=model.connection.address,
                api_key=self.api_key(model.connection),
                timeout_seconds=choice.limits.timeout_seconds,
                max_output_tokens=choice.limits.max_output_tokens,
                dimensions=choice.dimensions,
            ),
            ConfiguredBy.INSTANCE,
            f"instance:{choice.task}:{'fallback' if fallback else 'primary'}",
            pricing=None if fallback else choice.pricing,
            fallback=fallback,
        )

    def _merge(
        self,
        rows: Sequence[AiConnection],
        choices: Sequence[AiTaskChoice],
        policy: AiInstancePolicy | None,
    ) -> InstanceAi:
        """Put the stored settings over the configuration file."""
        stored = {row.id: _stored_connection(row) for row in rows}
        connections = {**self.configured, **stored}
        profiles = tuple(
            _configured_choice(AiTask.EMBEDDING, settings, stored)
            for settings in self._config.embedding_profiles()
        )
        tasks = {
            task: _configured_choice(task, settings, stored)
            for task in AiTask
            if (settings := self._config.tasks.get(task)) is not None
        }
        for row in choices:
            task = AiTask(row.task)
            tasks.pop(task, None)  # without its connection a stored choice serves nothing
            primary = connections.get(row.connection_id)
            if primary is not None:
                tasks[task] = _stored_choice(row, primary, connections, self.limits(task))
        return InstanceAi(self._policy(policy), connections, tasks, profiles)

    def _policy(self, stored: AiInstancePolicy | None) -> Policy:
        """Return the stored policy, else the one of the configuration file."""
        if stored is None:
            return Policy(
                self._config.mode,
                self._config.allow_org_overrides,
                self._config.org_providers,
                tuple(normalize(str(url)) for url in self._config.org_endpoints),
                Origin.CONFIG,
            )
        return Policy(
            AiMode(stored.mode),
            stored.allow_org_overrides,
            tuple(ProviderName(name) for name in stored.org_providers),
            tuple(stored.org_endpoints),
            Origin.DATABASE,
        )


def normalize(url: str) -> str:
    """Compare endpoint addresses without a trailing slash."""
    return url.rstrip("/")


def key_bytes(api_key: SecretStr) -> bytes:
    """Return an entered key without surrounding spaces; it must fit in an HTTP header."""
    key = api_key.get_secret_value().strip()
    if not key or not key.isascii() or not key.isprintable() or " " in key:
        raise InvalidInputError(
            "The API key has characters that a key cannot have", code="api_key_invalid"
        )
    return key.encode()


def connection_context(connection_id: str) -> bytes:
    """Bind a sealed key to its connection."""
    return f"ai-connection:{connection_id}".encode()


def _configured(config: AiConfig) -> Iterable[Connection]:
    """Return the connection of each endpoint in the configuration file."""
    settings = [task for name in AiTask if (task := config.tasks.get(name)) is not None]
    if config.embedding_next is not None:
        settings.append(config.embedding_next)
    for task in settings:
        yield _configured_connection(task)
        if task.fallback is not None:
            yield _configured_connection(task.fallback)


def _configured_connection(endpoint: AiEndpointConfig) -> Connection:
    """Describe an endpoint of the file; the same provider and address give the same id."""
    provider = endpoint.provider
    base_url = normalize(str(endpoint.base_url)) if endpoint.base_url else None
    if base_url == PROVIDERS[provider].default_base_url:
        base_url = None
    identifier = provider.value
    if base_url is not None:
        identifier += f"-{hashlib.sha256(base_url.encode()).hexdigest()[:12]}"
    return Connection(identifier, provider, base_url, Origin.CONFIG, secret_ref=endpoint.secret_ref)


def _configured_choice(
    task: AiTask, settings: AiTaskConfig, stored: Mapping[str, Connection]
) -> TaskChoice:
    """Return the choice of the file, with the connections that an admin changed."""

    def choice(endpoint: AiEndpointConfig) -> ModelChoice:
        """Prefer the stored connection with the same id."""
        connection = _configured_connection(endpoint)
        return ModelChoice(stored.get(connection.id, connection), endpoint.model)

    embedding = settings if isinstance(settings, EmbeddingTaskConfig) else None
    return TaskChoice(
        task,
        Origin.CONFIG,
        choice(settings),
        choice(settings.fallback) if settings.fallback else None,
        TaskLimits.of(settings),
        settings.pricing,
        embedding.profile if embedding else None,
        embedding.dimensions if embedding else None,
    )


def _stored_connection(row: AiConnection) -> Connection:
    """Describe a stored connection."""
    return Connection(
        row.id,
        ProviderName(row.provider),
        row.base_url,
        Origin.DATABASE,
        name=row.name,
        sealed_key=row.credentials,
    )


def _stored_choice(
    row: AiTaskChoice,
    primary: Connection,
    connections: Mapping[str, Connection],
    limits: TaskLimits,
) -> TaskChoice:
    """Describe a stored choice; a fallback without its connection is left out."""
    fallback = None
    if row.fallback_connection_id is not None and row.fallback_model is not None:
        connection = connections.get(row.fallback_connection_id)
        fallback = ModelChoice(connection, row.fallback_model) if connection else None
    pricing = None
    if row.currency is not None and row.input_price is not None:
        pricing = AiPricing(
            currency=row.currency,
            input_per_million_tokens=row.input_price,
            output_per_million_tokens=row.output_price or 0,
        )
    return TaskChoice(
        AiTask(row.task),
        Origin.DATABASE,
        ModelChoice(primary, row.model),
        fallback,
        limits,
        pricing,
    )
