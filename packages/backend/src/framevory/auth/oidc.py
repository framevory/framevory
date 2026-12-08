import base64
import hashlib
import json
import secrets
import time
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass
from typing import Any, Literal
from urllib.parse import urlencode
from uuid import UUID

import httpx
import jwt
from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from framevory.audit.models import AuditResult
from framevory.audit.service import AuditEntry, AuditLog
from framevory.auth.models import OidcIdentity, User, UserStatus
from framevory.common.clock import utcnow
from framevory.common.errors import AuthenticationError, ConflictError, NotFoundError
from framevory.config.schema import OidcProviderConfig
from framevory.config.secrets import SecretResolver

ALLOWED_ALGORITHMS = ("RS256", "RS384", "RS512", "PS256", "PS384", "PS512", "ES256", "ES384")
METADATA_TTL_SECONDS = 3600
FLOW_TTL_SECONDS = 600
CLOCK_LEEWAY_SECONDS = 60
FLOW_PREFIX = "fv:oidc:flow:"

FlowMode = Literal["login", "link"]


class OidcError(AuthenticationError):
    """The external sign-in could not be completed."""

    code = "oidc_failed"


@dataclass(frozen=True)
class ProviderMetadata:
    """Endpoints published by the provider's discovery document."""

    issuer: str
    authorization_endpoint: str
    token_endpoint: str
    jwks_uri: str
    token_auth_methods: tuple[str, ...]


@dataclass(frozen=True)
class OidcFlow:
    """Server-side state of one sign-in attempt, keyed by the hash of its state value."""

    provider_id: str
    nonce: str
    verifier: str
    mode: FlowMode
    user_id: str | None = None


@dataclass(frozen=True)
class FinishedFlow:
    """Result of a completed callback."""

    mode: FlowMode
    user_id: UUID


class OidcProvider:
    """Authorization code flow with PKCE against one configured provider."""

    def __init__(
        self,
        config: OidcProviderConfig,
        client_secret: str | None,
        http: httpx.AsyncClient,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self.config = config
        self._client_secret = client_secret
        self._http = http
        self._clock = clock
        self._metadata: ProviderMetadata | None = None
        self._metadata_expires = 0.0
        self._keys: dict[str, jwt.PyJWK] = {}

    async def metadata(self) -> ProviderMetadata:
        """Return discovery metadata, refreshed hourly, after checking the issuer."""
        if self._metadata is not None and self._clock() < self._metadata_expires:
            return self._metadata
        configured = str(self.config.issuer).rstrip("/")
        document = await self._get_json(f"{configured}/.well-known/openid-configuration")
        issuer = str(document.get("issuer", ""))
        if issuer.rstrip("/") != configured:
            raise OidcError("The provider reported an unexpected issuer")
        try:
            self._metadata = ProviderMetadata(
                issuer=issuer,
                authorization_endpoint=str(document["authorization_endpoint"]),
                token_endpoint=str(document["token_endpoint"]),
                jwks_uri=str(document["jwks_uri"]),
                token_auth_methods=tuple(
                    document.get("token_endpoint_auth_methods_supported", ["client_secret_basic"])
                ),
            )
        except KeyError as exc:
            raise OidcError("The provider discovery document is incomplete") from exc
        self._metadata_expires = self._clock() + METADATA_TTL_SECONDS
        return self._metadata

    async def authorization_url(
        self, *, redirect_uri: str, state: str, nonce: str, verifier: str
    ) -> str:
        """Build the URL that sends the browser to the provider."""
        metadata = await self.metadata()
        query = urlencode(
            {
                "response_type": "code",
                "client_id": self.config.client_id,
                "redirect_uri": redirect_uri,
                "scope": " ".join(self.config.scopes),
                "state": state,
                "nonce": nonce,
                "code_challenge": _code_challenge(verifier),
                "code_challenge_method": "S256",
            }
        )
        separator = "&" if "?" in metadata.authorization_endpoint else "?"
        return f"{metadata.authorization_endpoint}{separator}{query}"

    async def exchange(self, code: str, *, redirect_uri: str, verifier: str) -> tuple[str, str]:
        """Exchange the code for an ID token and return its issuer and subject."""
        metadata = await self.metadata()
        form = {
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": redirect_uri,
            "code_verifier": verifier,
            "client_id": self.config.client_id,
        }
        auth = httpx.Auth()
        if self._client_secret is not None:
            if "client_secret_basic" in metadata.token_auth_methods:
                auth = httpx.BasicAuth(self.config.client_id, self._client_secret)
            else:
                form["client_secret"] = self._client_secret
        try:
            response = await self._http.post(metadata.token_endpoint, data=form, auth=auth)
        except httpx.HTTPError as exc:
            raise OidcError("The provider could not be reached") from exc
        if response.status_code != httpx.codes.OK:
            raise OidcError("The provider refused the authorization code")
        try:
            id_token = response.json().get("id_token")
        except (ValueError, AttributeError) as exc:
            raise OidcError("The provider returned an unexpected token response") from exc
        if not isinstance(id_token, str):
            raise OidcError("The provider returned no ID token")
        return metadata.issuer, id_token

    async def verify(self, id_token: str, *, issuer: str, nonce: str) -> str:
        """Validate signature, issuer, audience, expiry and nonce; return the subject."""
        try:
            header = jwt.get_unverified_header(id_token)
            algorithm = header.get("alg")
            if algorithm not in ALLOWED_ALGORITHMS:
                raise OidcError("The ID token uses an unsupported algorithm")
            key = await self._signing_key(str(header.get("kid", "")))
            claims: dict[str, Any] = jwt.decode(
                id_token,
                key=key,
                algorithms=[algorithm],
                audience=self.config.client_id,
                issuer=issuer,
                leeway=CLOCK_LEEWAY_SECONDS,
                options={"require": ["iss", "sub", "aud", "exp", "iat"]},
            )
        except jwt.PyJWTError as exc:
            raise OidcError("The ID token is not valid") from exc
        if not secrets.compare_digest(str(claims.get("nonce", "")), nonce):
            raise OidcError("The ID token does not match this sign-in")
        audiences = claims["aud"] if isinstance(claims["aud"], list) else [claims["aud"]]
        if len(audiences) > 1 and claims.get("azp") != self.config.client_id:
            raise OidcError("The ID token was issued to another client")
        return str(claims["sub"])

    async def _signing_key(self, kid: str) -> jwt.PyJWK:
        """Return the provider key with this id, reloading the key set once if unknown."""
        if kid not in self._keys:
            metadata = await self.metadata()
            key_set = jwt.PyJWKSet.from_dict(await self._get_json(metadata.jwks_uri))
            self._keys = {key.key_id: key for key in key_set.keys if key.key_id}
        if kid not in self._keys:
            raise OidcError("The ID token is signed with an unknown key")
        return self._keys[kid]

    async def _get_json(self, url: str) -> dict[str, Any]:
        """Fetch a JSON document from the provider."""
        try:
            response = await self._http.get(url)
            response.raise_for_status()
            document = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise OidcError("The provider could not be reached") from exc
        if not isinstance(document, dict):
            raise OidcError("The provider returned an unexpected document")
        return document


class OidcService:
    """External sign-in that maps identities by issuer and subject and fails closed."""

    def __init__(
        self,
        providers: Sequence[OidcProviderConfig],
        secrets: SecretResolver,
        redis: Redis,
        audit: AuditLog,
        http: httpx.AsyncClient,
    ) -> None:
        self._providers = {
            config.id: OidcProvider(
                config,
                secrets.resolve(config.client_secret_ref).get_secret_value()
                if config.client_secret_ref
                else None,
                http,
            )
            for config in providers
        }
        self._redis = redis
        self._audit = audit

    def providers(self) -> list[OidcProviderConfig]:
        """Return the configured providers in configuration order."""
        return [provider.config for provider in self._providers.values()]

    async def start(
        self,
        provider_id: str,
        *,
        redirect_uri: str,
        mode: FlowMode,
        user_id: UUID | None = None,
    ) -> tuple[str, str]:
        """Begin a sign-in and return the provider URL and the state for the browser cookie."""
        provider = self._provider(provider_id)
        state, nonce, verifier = (secrets.token_urlsafe(32) for _ in range(3))
        flow = OidcFlow(provider_id, nonce, verifier, mode, str(user_id) if user_id else None)
        await self._redis.set(_flow_key(state), json.dumps(asdict(flow)), ex=FLOW_TTL_SECONDS)
        url = await provider.authorization_url(
            redirect_uri=redirect_uri, state=state, nonce=nonce, verifier=verifier
        )
        return url, state

    async def finish(
        self,
        db: AsyncSession,
        provider_id: str,
        *,
        state: str,
        cookie_state: str | None,
        code: str,
        redirect_uri: str,
    ) -> FinishedFlow:
        """Complete a callback: check state, validate the ID token and map the identity."""
        if not cookie_state or not secrets.compare_digest(state, cookie_state):
            raise OidcError("This sign-in was started in another browser")
        raw = await self._redis.getdel(_flow_key(state))
        if raw is None:
            raise OidcError("This sign-in has expired")
        flow = OidcFlow(**json.loads(raw))
        if flow.provider_id != provider_id:
            raise OidcError("This sign-in belongs to another provider")
        provider = self._provider(provider_id)
        issuer, id_token = await provider.exchange(
            code, redirect_uri=redirect_uri, verifier=flow.verifier
        )
        subject = await provider.verify(id_token, issuer=issuer, nonce=flow.nonce)
        if flow.mode == "link" and flow.user_id:
            user_id = UUID(flow.user_id)
            await self._link(db, user_id, issuer, subject)
            return FinishedFlow("link", user_id)
        return FinishedFlow("login", await self._mapped_user(db, issuer, subject))

    async def identities(self, db: AsyncSession, user_id: UUID) -> Sequence[OidcIdentity]:
        """Return the external identities linked to a user."""
        return (
            await db.scalars(
                select(OidcIdentity)
                .where(OidcIdentity.user_id == user_id)
                .order_by(OidcIdentity.created_at)
            )
        ).all()

    async def unlink(self, db: AsyncSession, user_id: UUID, identity_id: UUID) -> None:
        """Remove one of the user's linked identities."""
        identity = await db.scalar(
            select(OidcIdentity).where(
                OidcIdentity.id == identity_id, OidcIdentity.user_id == user_id
            )
        )
        if identity is None:
            raise NotFoundError("Identity not found")
        user = await db.get_one(User, user_id)
        if user.password_hash is None and len(await self.identities(db, user_id)) == 1:
            raise ConflictError(
                "Set a password before removing your last sign-in method",
                code="last_sign_in_method",
            )
        await db.delete(identity)
        await self._audit.record(
            db, AuditEntry("auth.identity_unlink", AuditResult.SUCCESS, actor_user_id=user_id)
        )

    async def _mapped_user(self, db: AsyncSession, issuer: str, subject: str) -> UUID:
        """Return the active user linked to an identity; unknown identities are refused."""
        user = await db.scalar(
            select(User)
            .join(OidcIdentity, OidcIdentity.user_id == User.id)
            .where(OidcIdentity.issuer == issuer, OidcIdentity.subject == subject)
        )
        if user is None or user.status != UserStatus.ACTIVE:
            raise OidcError(
                "This external account is not linked to an active user", code="oidc_unmapped"
            )
        user.last_login_at = utcnow()
        return user.id

    async def _link(self, db: AsyncSession, user_id: UUID, issuer: str, subject: str) -> None:
        """Link an identity to a user unless another user already holds it."""
        owner = await db.scalar(
            select(OidcIdentity.user_id).where(
                OidcIdentity.issuer == issuer, OidcIdentity.subject == subject
            )
        )
        if owner is not None and owner != user_id:
            raise ConflictError(
                "This external account is linked to another user", code="identity_in_use"
            )
        if owner is None:
            db.add(OidcIdentity(user_id=user_id, issuer=issuer, subject=subject))
            await self._audit.record(
                db, AuditEntry("auth.identity_link", AuditResult.SUCCESS, actor_user_id=user_id)
            )

    def _provider(self, provider_id: str) -> OidcProvider:
        """Return a configured provider or raise not found."""
        provider = self._providers.get(provider_id)
        if provider is None:
            raise NotFoundError("Sign-in provider not found")
        return provider


def _flow_key(state: str) -> str:
    """Return the Redis key for a state value without storing the value itself."""
    return FLOW_PREFIX + hashlib.sha256(state.encode("utf-8")).hexdigest()


def _code_challenge(verifier: str) -> str:
    """Return the S256 PKCE challenge for a verifier."""
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")
