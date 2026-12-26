from dataclasses import dataclass
from enum import StrEnum
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, SecretStr
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from framevory.audit.models import AuditResult
from framevory.audit.service import AuditEntry, AuditLog
from framevory.common.crypto import SecretBox, SecretBoxError
from framevory.common.errors import InvalidInputError, NotFoundError
from framevory.config.schema import DEFAULT_ENTRA_TENANT, ConnectorsConfig, EntraTenant
from framevory.config.secrets import SecretResolver
from framevory.connectors.models import ConnectorApp
from framevory.sources.models import CLOUD_KINDS, SourceKind


class AppOrigin(StrEnum):
    """Where the app of a provider comes from."""

    CONFIG = "config"
    DATABASE = "database"


@dataclass(frozen=True)
class AppCredentials:
    """The OAuth client of one provider; the tenant belongs to Microsoft only."""

    client_id: str
    client_secret: str
    tenant: str | None = None


class AppInput(BaseModel):
    """An app that an instance admin enters; the secret is write-only."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    client_id: str = Field(min_length=1, max_length=255)
    client_secret: SecretStr | None = Field(default=None, min_length=1, max_length=4096)
    tenant: EntraTenant | None = None


@dataclass(frozen=True)
class AppView:
    """The app of a provider without its secret."""

    provider: SourceKind
    origin: AppOrigin | None = None
    client_id: str | None = None
    tenant: str | None = None


class ConnectorApps:
    """OAuth apps of the cloud providers; an entered app replaces the one in the configuration."""

    def __init__(
        self,
        config: ConnectorsConfig,
        secrets: SecretResolver,
        box: SecretBox,
        session_factory: async_sessionmaker[AsyncSession],
        audit: AuditLog,
    ) -> None:
        self._configured = _configured(config, secrets)
        self._box = box
        self._session_factory = session_factory
        self._audit = audit

    async def available(self) -> set[SourceKind]:
        """Return the providers that have an app."""
        async with self._session_factory() as db:
            stored = await db.scalars(select(ConnectorApp.provider))
            return {SourceKind(kind) for kind in stored} | set(self._configured)

    async def find(self, kind: SourceKind) -> AppCredentials | None:
        """Return the app of a provider with its secret."""
        async with self._session_factory() as db:
            stored = await db.get(ConnectorApp, kind.value)
        if stored is None:
            return self._configured.get(kind)
        try:
            secret = self._box.open(stored.client_secret, context=_context(kind)).decode()
        except SecretBoxError as exc:
            raise InvalidInputError(
                "The secret of the app cannot be read; enter it again",
                code="connector_app_unreadable",
            ) from exc
        return AppCredentials(stored.client_id, secret, stored.tenant)

    async def views(self, db: AsyncSession) -> list[AppView]:
        """Describe the app of every provider without secrets."""
        stored = {row.provider: row for row in await db.scalars(select(ConnectorApp))}
        return [self._view(kind, stored.get(kind)) for kind in sorted(CLOUD_KINDS)]

    async def save(
        self, db: AsyncSession, actor_id: UUID, kind: SourceKind, value: AppInput
    ) -> AppView:
        """Store the app of a provider; without a new secret the client must stay the same."""
        if kind != SourceKind.MICROSOFT and value.tenant is not None:
            raise InvalidInputError("Only a Microsoft app has a tenant")
        stored = await db.get(ConnectorApp, kind.value)
        if value.client_secret is not None:
            secret = value.client_secret.get_secret_value().encode()
            sealed = self._box.seal(secret, context=_context(kind))
        elif stored is not None and stored.client_id == value.client_id:
            sealed = stored.client_secret
        else:
            raise InvalidInputError(
                "Enter the client secret of this app", code="client_secret_required"
            )
        if stored is None:
            stored = ConnectorApp(provider=kind.value)
            db.add(stored)
        stored.client_id = value.client_id
        stored.client_secret = sealed
        if kind == SourceKind.MICROSOFT:
            stored.tenant = value.tenant or DEFAULT_ENTRA_TENANT
        stored.updated_by = actor_id
        await self._record(db, actor_id, "connector.app.set", kind)
        await db.flush()
        return self._view(kind, stored)

    async def delete(self, db: AsyncSession, actor_id: UUID, kind: SourceKind) -> None:
        """Remove an entered app; the app in the configuration file serves again."""
        stored = await db.get(ConnectorApp, kind.value)
        if stored is None:
            raise NotFoundError("This provider has no entered app")
        await db.delete(stored)
        await self._record(db, actor_id, "connector.app.delete", kind)

    def _view(self, kind: SourceKind, stored: ConnectorApp | None) -> AppView:
        """Describe the entered app, else the configured one."""
        if stored is not None:
            return AppView(kind, AppOrigin.DATABASE, stored.client_id, stored.tenant)
        configured = self._configured.get(kind)
        if configured is not None:
            return AppView(kind, AppOrigin.CONFIG, configured.client_id, configured.tenant)
        return AppView(kind)

    async def _record(
        self, db: AsyncSession, actor_id: UUID, action: str, kind: SourceKind
    ) -> None:
        """Audit a change of an app without its values."""
        await self._audit.record(
            db,
            AuditEntry(
                action=action,
                result=AuditResult.SUCCESS,
                actor_user_id=actor_id,
                target_type="connector",
                target_id=kind.value,
            ),
        )


def _context(kind: SourceKind) -> bytes:
    """Bind a sealed secret to its provider."""
    return f"connector-app:{kind.value}".encode()


def _configured(
    config: ConnectorsConfig, secrets: SecretResolver
) -> dict[SourceKind, AppCredentials]:
    """Return the apps of the configuration file with their secrets."""
    apps: dict[SourceKind, AppCredentials] = {}
    if config.google_drive is not None:
        google = config.google_drive
        secret = secrets.resolve(google.client_secret_ref).get_secret_value()
        apps[SourceKind.GOOGLE_DRIVE] = AppCredentials(google.client_id, secret)
    if config.microsoft is not None:
        entra = config.microsoft
        secret = secrets.resolve(entra.client_secret_ref).get_secret_value()
        apps[SourceKind.MICROSOFT] = AppCredentials(entra.client_id, secret, entra.tenant)
    return apps
