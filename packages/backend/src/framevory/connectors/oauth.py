import asyncio
import base64
import hashlib
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlencode

import httpx

from framevory.common.errors import InvalidInputError
from framevory.connectors.http import CredentialsRevokedError, ProviderHttp
from framevory.storage.ports import StorageUnavailableError

EXPIRY_MARGIN_SECONDS = 60
DEFAULT_EXPIRES_SECONDS = 3600

Clock = Callable[[], float]
Rotate = Callable[[str], Awaitable[None]]


class ConnectFailedError(InvalidInputError):
    """The provider did not complete the authorization."""

    code = "connect_failed"


@dataclass(frozen=True)
class OAuthApp:
    """An OAuth client registered by the operator with one provider."""

    client_id: str
    client_secret: str
    authorize_url: str
    token_url: str
    scopes: tuple[str, ...]
    authorize_params: tuple[tuple[str, str], ...] = ()


@dataclass(frozen=True)
class TokenGrant:
    """Tokens returned by the provider's token endpoint."""

    access_token: str
    expires_in: int
    refresh_token: str | None


class OAuthClient:
    """Authorization code flow with PKCE and refresh token renewal."""

    def __init__(self, app: OAuthApp, http: ProviderHttp) -> None:
        self.app = app
        self._http = http

    def authorization_url(self, *, redirect_uri: str, state: str, verifier: str) -> str:
        """Build the URL that asks the user to grant read access."""
        query = urlencode(
            {
                "response_type": "code",
                "client_id": self.app.client_id,
                "redirect_uri": redirect_uri,
                "scope": " ".join(self.app.scopes),
                "state": state,
                "code_challenge": code_challenge(verifier),
                "code_challenge_method": "S256",
                **dict(self.app.authorize_params),
            }
        )
        separator = "&" if "?" in self.app.authorize_url else "?"
        return f"{self.app.authorize_url}{separator}{query}"

    async def exchange(self, code: str, *, redirect_uri: str, verifier: str) -> TokenGrant:
        """Exchange an authorization code; a grant without a refresh token is refused."""
        response = await self._http.post_form(
            self.app.token_url,
            self._form(
                grant_type="authorization_code",
                code=code,
                redirect_uri=redirect_uri,
                code_verifier=verifier,
            ),
        )
        if response.status_code != httpx.codes.OK:
            if _document(response).get("error") == "invalid_client":
                raise ConnectFailedError(
                    "The provider refused the client ID or the secret", code="connector_app_refused"
                )
            raise ConnectFailedError("The provider refused the authorization code")
        grant = _grant(_document(response))
        if grant is None or grant.refresh_token is None:
            raise ConnectFailedError("The provider returned no refresh token")
        return grant

    async def refresh(self, refresh_token: str) -> TokenGrant:
        """Get a new access token; a refused refresh token means the access was revoked."""
        response = await self._http.post_form(
            self.app.token_url, self._form(grant_type="refresh_token", refresh_token=refresh_token)
        )
        refused = response.status_code == httpx.codes.BAD_REQUEST
        if refused and _document(response).get("error") == "invalid_grant":
            raise CredentialsRevokedError
        if response.status_code != httpx.codes.OK:
            raise StorageUnavailableError("The provider did not renew the access token")
        grant = _grant(_document(response))
        if grant is None:
            raise StorageUnavailableError("The provider returned an unexpected token response")
        return grant

    def _form(self, **values: str) -> dict[str, str]:
        """Add the client credentials to a token request."""
        return {**values, "client_id": self.app.client_id, "client_secret": self.app.client_secret}


class TokenCache:
    """Access tokens of this process by refresh token digest, dropped before they expire."""

    def __init__(self, clock: Clock = time.monotonic) -> None:
        self._clock = clock
        self._tokens: dict[str, tuple[str, float]] = {}

    def get(self, key: str) -> str | None:
        """Return a token that is still valid for at least the margin."""
        entry = self._tokens.get(key)
        if entry is None or entry[1] <= self._clock():
            return None
        return entry[0]

    def put(self, key: str, token: str, expires_in: int) -> None:
        """Keep a token until shortly before it expires and drop expired ones."""
        now = self._clock()
        self._tokens = {k: v for k, v in self._tokens.items() if v[1] > now}
        self._tokens[key] = (token, now + max(expires_in - EXPIRY_MARGIN_SECONDS, 0))


class RefreshingToken:
    """The access token of one stored refresh token; a rotated refresh token is saved."""

    def __init__(
        self, oauth: OAuthClient, refresh_token: str, cache: TokenCache, rotate: Rotate
    ) -> None:
        self._oauth = oauth
        self._refresh_token = refresh_token
        self._cache = cache
        self._rotate = rotate
        self._lock = asyncio.Lock()

    async def access_token(self, *, renew: bool = False) -> str:
        """Return a cached access token or renew it with the refresh token."""
        cached = None if renew else self._cache.get(self._key())
        if cached is not None:
            return cached
        async with self._lock:
            grant = await self._oauth.refresh(self._refresh_token)
            if grant.refresh_token and grant.refresh_token != self._refresh_token:
                self._refresh_token = grant.refresh_token
                await self._rotate(grant.refresh_token)
            self._cache.put(self._key(), grant.access_token, grant.expires_in)
            return grant.access_token

    def _key(self) -> str:
        """Return the cache key of the current refresh token."""
        return token_key(self._refresh_token)


def token_key(refresh_token: str) -> str:
    """Return the cache key of a refresh token without keeping the token itself."""
    return hashlib.sha256(refresh_token.encode("utf-8")).hexdigest()


def code_challenge(verifier: str) -> str:
    """Return the S256 PKCE challenge for a verifier."""
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")


def _document(response: httpx.Response) -> dict[str, Any]:
    """Return the JSON object of a token response, or an empty one."""
    try:
        document = response.json()
    except ValueError:
        return {}
    return document if isinstance(document, dict) else {}


def _grant(document: dict[str, Any]) -> TokenGrant | None:
    """Read a token grant; None when it has no access token."""
    access_token = document.get("access_token")
    if not isinstance(access_token, str) or not access_token:
        return None
    refresh_token = document.get("refresh_token")
    expires_in = document.get("expires_in", DEFAULT_EXPIRES_SECONDS)
    return TokenGrant(
        access_token=access_token,
        expires_in=int(expires_in) if str(expires_in).isdigit() else DEFAULT_EXPIRES_SECONDS,
        refresh_token=refresh_token if isinstance(refresh_token, str) and refresh_token else None,
    )
