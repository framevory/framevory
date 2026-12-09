from collections.abc import AsyncIterator

import httpx
import pytest
import respx

from framevory.connectors.http import (
    MAX_ATTEMPTS,
    AuthorizedApi,
    CredentialsRevokedError,
    ProviderHttp,
    ranged_body,
)
from framevory.storage.ports import ByteRange, StorageUnavailableError

API = "https://api.example.test/items"


class Tokens:
    """Access tokens that count renewals."""

    def __init__(self) -> None:
        self.renewals = 0

    async def access_token(self, *, renew: bool = False) -> str:
        """Return token-0 first and a new token after each renewal."""
        if renew:
            self.renewals += 1
        return f"token-{self.renewals}"


@pytest.fixture
async def client() -> AsyncIterator[httpx.AsyncClient]:
    """Return an HTTP client for respx routes."""
    async with httpx.AsyncClient() as http:
        yield http


def _api(client: httpx.AsyncClient, waits: list[float], tokens: Tokens) -> AuthorizedApi:
    """Return an API client that records its waits instead of sleeping."""

    async def sleep(seconds: float) -> None:
        waits.append(seconds)

    return AuthorizedApi(ProviderHttp(client, sleep), client, tokens)


@respx.mock
async def test_throttled_requests_wait_for_retry_after(client: httpx.AsyncClient) -> None:
    """A 429 waits for Retry-After and a rate-limit 403 backs off before retrying."""
    respx.get(API).mock(
        side_effect=[
            httpx.Response(429, headers={"Retry-After": "7"}),
            httpx.Response(403, json={"error": {"errors": [{"reason": "userRateLimitExceeded"}]}}),
            httpx.Response(503),
            httpx.Response(200, json={"ok": True}),
        ]
    )
    waits: list[float] = []
    assert await _api(client, waits, Tokens()).get_json(API) == {"ok": True}
    assert waits == [7.0, 2.0, 4.0]


@respx.mock
async def test_retries_stop_after_the_last_attempt(client: httpx.AsyncClient) -> None:
    """A provider that keeps failing gives up and reports it as unavailable."""
    route = respx.get(API).mock(return_value=httpx.Response(503, headers={"Retry-After": "999"}))
    waits: list[float] = []
    with pytest.raises(StorageUnavailableError):
        await _api(client, waits, Tokens()).get_json(API)
    assert route.call_count == MAX_ATTEMPTS
    assert waits == [60.0] * (MAX_ATTEMPTS - 1)


@respx.mock
async def test_forbidden_without_rate_limit_is_not_retried(client: httpx.AsyncClient) -> None:
    """A permission 403 is final and reads as not found."""
    route = respx.get(API).mock(
        return_value=httpx.Response(403, json={"error": {"errors": [{"reason": "forbidden"}]}})
    )
    with pytest.raises(Exception, match="not available"):
        await _api(client, [], Tokens()).get_json(API)
    assert route.call_count == 1


@respx.mock
async def test_refused_token_is_renewed_once(client: httpx.AsyncClient) -> None:
    """A 401 renews the token once; a second 401 means the access was revoked."""
    route = respx.get(API)
    route.mock(side_effect=[httpx.Response(401), httpx.Response(200, json={"n": 1})])
    tokens = Tokens()
    assert await _api(client, [], tokens).get_json(API) == {"n": 1}
    assert route.calls[1].request.headers["authorization"] == "Bearer token-1"
    route.mock(return_value=httpx.Response(401))
    with pytest.raises(CredentialsRevokedError):
        await _api(client, [], tokens).get(API)
    assert tokens.renewals == 2


@respx.mock
async def test_whole_file_answers_are_cut_to_the_range(client: httpx.AsyncClient) -> None:
    """A provider that ignores Range still yields only the requested bytes."""
    respx.get(API).respond(200, content=b"0123456789")
    async with client.stream("GET", API) as response:
        parts = [chunk async for chunk in ranged_body(response, ByteRange(3, 6))]
    assert b"".join(parts) == b"3456"
