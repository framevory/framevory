from collections.abc import AsyncIterator
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
import respx

from framevory.connectors.http import CredentialsRevokedError, ProviderHttp
from framevory.connectors.oauth import (
    ConnectFailedError,
    OAuthApp,
    OAuthClient,
    RefreshingToken,
    TokenCache,
    code_challenge,
)
from framevory.storage.ports import StorageUnavailableError

TOKEN_URL = "https://login.example.test/token"
APP = OAuthApp(
    client_id="client",
    client_secret="secret",
    authorize_url="https://login.example.test/authorize?tenant=a",
    token_url=TOKEN_URL,
    scopes=("files.read", "offline"),
    authorize_params=(("prompt", "consent"),),
)


@pytest.fixture
async def oauth() -> AsyncIterator[OAuthClient]:
    """Return an OAuth client whose retries do not sleep."""

    async def sleep(_: float) -> None:
        return None

    async with httpx.AsyncClient() as client:
        yield OAuthClient(APP, ProviderHttp(client, sleep))


def test_authorization_url_asks_for_pkce_and_scopes(oauth: OAuthClient) -> None:
    """The consent URL carries the S256 challenge, the scopes and the extra parameters."""
    url = oauth.authorization_url(redirect_uri="https://fv.test/cb", state="s1", verifier="v" * 64)
    query = {key: values[0] for key, values in parse_qs(urlparse(url).query).items()}
    assert url.startswith("https://login.example.test/authorize?tenant=a&")
    assert query == {
        "tenant": "a",
        "response_type": "code",
        "client_id": "client",
        "redirect_uri": "https://fv.test/cb",
        "scope": "files.read offline",
        "state": "s1",
        "code_challenge": code_challenge("v" * 64),
        "code_challenge_method": "S256",
        "prompt": "consent",
    }


@respx.mock
async def test_exchange_needs_a_refresh_token(oauth: OAuthClient) -> None:
    """A grant without a refresh token or a refused code does not connect."""
    route = respx.post(TOKEN_URL)
    route.respond(200, json={"access_token": "a", "expires_in": 60})
    with pytest.raises(ConnectFailedError):
        await oauth.exchange("code", redirect_uri="https://fv.test/cb", verifier="v")
    form = parse_qs(route.calls[0].request.content.decode())
    assert (form["code_verifier"], form["client_secret"]) == (["v"], ["secret"])
    route.respond(400, json={"error": "invalid_grant"})
    with pytest.raises(ConnectFailedError) as refused:
        await oauth.exchange("code", redirect_uri="https://fv.test/cb", verifier="v")
    assert refused.value.code == "connect_failed"
    route.respond(401, json={"error": "invalid_client"})
    with pytest.raises(ConnectFailedError) as wrong_app:
        await oauth.exchange("code", redirect_uri="https://fv.test/cb", verifier="v")
    assert wrong_app.value.code == "connector_app_refused"


@respx.mock
async def test_refused_refresh_token_means_revoked(oauth: OAuthClient) -> None:
    """invalid_grant marks the access as revoked; other failures can be retried later."""
    route = respx.post(TOKEN_URL)
    route.respond(400, json={"error": "invalid_grant"})
    with pytest.raises(CredentialsRevokedError):
        await oauth.refresh("old")
    route.respond(400, json={"error": "invalid_client"})
    with pytest.raises(StorageUnavailableError):
        await oauth.refresh("old")


@respx.mock
async def test_rotated_refresh_token_is_saved_and_cached(oauth: OAuthClient) -> None:
    """A new refresh token is handed to the store and its access token is reused."""
    route = respx.post(TOKEN_URL)
    route.respond(200, json={"access_token": "a1", "expires_in": 3600, "refresh_token": "r2"})
    saved: list[str] = []

    async def rotate(token: str) -> None:
        saved.append(token)

    now = [0.0]
    tokens = RefreshingToken(oauth, "r1", TokenCache(lambda: now[0]), rotate)
    assert await tokens.access_token() == "a1"
    assert await tokens.access_token() == "a1"
    assert (saved, route.call_count) == (["r2"], 1)
    now[0] = 3541.0
    route.respond(200, json={"access_token": "a2", "expires_in": 3600})
    assert await tokens.access_token() == "a2"
    assert parse_qs(route.calls[1].request.content.decode())["refresh_token"] == ["r2"]
