import asyncio
import json
import logging
from dataclasses import dataclass
from uuid import UUID

import httpx
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from framevory.common.crypto import SecretBox, SecretBoxError
from framevory.common.errors import DomainError, InvalidInputError
from framevory.config.schema import ConnectorsConfig
from framevory.config.secrets import SecretResolver
from framevory.connectors import google_drive, microsoft
from framevory.connectors.base import CloudDrive, CloudFolder
from framevory.connectors.google_drive import GoogleDrive
from framevory.connectors.http import AuthorizedApi, ProviderHttp, Sleep, TokenSource
from framevory.connectors.microsoft import GraphDrive
from framevory.connectors.oauth import (
    OAuthApp,
    OAuthClient,
    RefreshingToken,
    TokenCache,
    TokenGrant,
    token_key,
)
from framevory.connectors.reader import CloudSourceReader
from framevory.db.context import set_request_context
from framevory.sources.models import Source, SourceKind, credentials_context
from framevory.storage.ports import StorageUnavailableError

logger = logging.getLogger(__name__)


class ConnectorNotConfiguredError(InvalidInputError):
    """The instance has no OAuth app for this provider."""

    code = "connector_not_configured"


class CloudSettings(BaseModel):
    """The connected account and the folder a cloud source reads."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    account: str = Field(max_length=320)
    root_id: str = Field(max_length=255)
    root_name: str = Field(max_length=1024)
    drive_id: str | None = Field(default=None, max_length=255)

    def folder(self) -> CloudFolder:
        """Return the source folder."""
        return CloudFolder(id=self.root_id, name=self.root_name, drive_id=self.drive_id)


class _StoredToken(BaseModel):
    """The sealed part of a cloud source's credentials."""

    model_config = ConfigDict(extra="forbid")

    refresh_token: str


@dataclass(frozen=True)
class Provider:
    """A configured provider: its OAuth client, API address and revoke endpoint."""

    kind: SourceKind
    oauth: OAuthClient
    api_url: str
    revoke_url: str | None = None


class Connectors:
    """The cloud providers the operator configured and the accounts connected to sources."""

    def __init__(
        self,
        config: ConnectorsConfig,
        secrets: SecretResolver,
        box: SecretBox,
        client: httpx.AsyncClient,
        session_factory: async_sessionmaker[AsyncSession],
        *,
        sleep: Sleep = asyncio.sleep,
    ) -> None:
        self._config = config
        self._box = box
        self._client = client
        self._session_factory = session_factory
        self._http = ProviderHttp(client, sleep)
        self._cache = TokenCache()
        self._providers = {
            provider.kind: provider for provider in _providers(config, secrets, self._http)
        }

    def available(self) -> list[SourceKind]:
        """Return the providers that sources can connect to."""
        return list(self._providers)

    def provider(self, kind: str) -> Provider:
        """Return a configured provider or refuse the request."""
        provider = self._providers.get(SourceKind(kind)) if kind in SourceKind else None
        if provider is None:
            raise ConnectorNotConfiguredError("This instance has no app for the provider")
        return provider

    def granted_drive(self, kind: str, grant: TokenGrant) -> CloudDrive:
        """Return the drive of an account that has just granted access."""
        provider = self.provider(kind)
        if grant.refresh_token is None:
            raise InvalidInputError("The provider returned no refresh token", code="connect_failed")
        self._cache.put(token_key(grant.refresh_token), grant.access_token, grant.expires_in)
        tokens = RefreshingToken(provider.oauth, grant.refresh_token, self._cache, _keep)
        return self._drive(provider, tokens, None)

    def source_drive(self, source: Source) -> CloudDrive:
        """Return the drive of a cloud source; a rotated refresh token is stored again."""
        provider = self.provider(source.kind)
        tenant_id, source_id = source.tenant_id, source.id

        async def rotate(refresh_token: str) -> None:
            await self._store(tenant_id, source_id, refresh_token)

        tokens = RefreshingToken(provider.oauth, self.refresh_token(source), self._cache, rotate)
        return self._drive(provider, tokens, self.settings(source).folder())

    def reader(self, source: Source) -> CloudSourceReader:
        """Return file access to a cloud source."""
        return CloudSourceReader(self.source_drive(source), self.settings(source).folder())

    @staticmethod
    def settings(source: Source) -> CloudSettings:
        """Return the stored account and folder of a cloud source."""
        try:
            return CloudSettings.model_validate(source.settings)
        except ValidationError as exc:
            raise InvalidInputError("The source settings are not valid") from exc

    def seal(self, source: Source, refresh_token: str) -> bytes:
        """Encrypt a refresh token for one source."""
        stored = _StoredToken(refresh_token=refresh_token).model_dump_json().encode()
        return self._box.seal(stored, context=credentials_context(source))

    def refresh_token(self, source: Source) -> str:
        """Decrypt the refresh token of a source."""
        if source.credentials is None:
            raise InvalidInputError("The source has no credentials", code="missing_credentials")
        try:
            opened = self._box.open(source.credentials, context=credentials_context(source))
            return _StoredToken.model_validate(json.loads(opened)).refresh_token
        except (SecretBoxError, ValueError) as exc:
            raise InvalidInputError(
                "The stored credentials cannot be read; reconnect the source",
                code="credentials_unreadable",
            ) from exc

    async def revoke(self, source: Source) -> None:
        """Ask the provider to revoke a source's token, where the provider offers it."""
        provider = self._providers.get(SourceKind(source.kind))
        if provider is None or provider.revoke_url is None:
            return
        try:
            token = self.refresh_token(source)
            response = await self._http.post_form(provider.revoke_url, {"token": token})
        except (DomainError, StorageUnavailableError):
            logger.warning("Revoking the token of source %s failed", source.id)
            return
        if response.status_code != httpx.codes.OK:
            logger.warning(
                "The provider refused to revoke the token of source %s: HTTP %s",
                source.id,
                response.status_code,
            )

    def _drive(
        self, provider: Provider, tokens: TokenSource, root: CloudFolder | None
    ) -> CloudDrive:
        """Build the drive adapter of a provider."""
        api = AuthorizedApi(self._http, self._client, tokens)
        if provider.kind == SourceKind.GOOGLE_DRIVE:
            return GoogleDrive(api, provider.api_url, root)
        return GraphDrive(
            api, provider.api_url, root, allow_insecure=self._config.allow_insecure_http
        )

    async def _store(self, tenant_id: UUID, source_id: UUID, refresh_token: str) -> None:
        """Replace the sealed refresh token after the provider rotated it."""
        async with self._session_factory() as db, db.begin():
            await set_request_context(db, tenant_id=tenant_id)
            source = await db.get(Source, source_id)
            if source is not None:
                source.credentials = self.seal(source, refresh_token)


async def _keep(refresh_token: str) -> None:
    """Keep a rotated token in memory only, before the source exists."""


def _providers(
    config: ConnectorsConfig, secrets: SecretResolver, http: ProviderHttp
) -> list[Provider]:
    """Build the providers whose OAuth app the operator configured."""
    providers: list[Provider] = []
    google = config.google_drive
    if google is not None:
        app = OAuthApp(
            client_id=google.client_id,
            client_secret=secrets.resolve(google.client_secret_ref).get_secret_value(),
            authorize_url=str(google.authorize_url),
            token_url=str(google.token_url),
            scopes=google_drive.SCOPES,
            authorize_params=google_drive.AUTHORIZE_PARAMS,
        )
        providers.append(
            Provider(
                SourceKind.GOOGLE_DRIVE,
                OAuthClient(app, http),
                str(google.api_url),
                str(google.revoke_url),
            )
        )
    entra = config.microsoft
    if entra is not None:
        authority = f"{str(entra.authority_url).rstrip('/')}/{entra.tenant}/oauth2/v2.0"
        app = OAuthApp(
            client_id=entra.client_id,
            client_secret=secrets.resolve(entra.client_secret_ref).get_secret_value(),
            authorize_url=f"{authority}/authorize",
            token_url=f"{authority}/token",
            scopes=microsoft.SCOPES,
        )
        providers.append(
            Provider(SourceKind.MICROSOFT, OAuthClient(app, http), str(entra.graph_url))
        )
    return providers
