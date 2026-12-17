import asyncio
import email.utils
import time
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping
from contextlib import asynccontextmanager
from typing import Any, Protocol

import httpx

from framevory.common.errors import InvalidInputError
from framevory.storage.ports import (
    STREAM_CHUNK_BYTES,
    ByteRange,
    ObjectNotFoundError,
    StorageUnavailableError,
)

MAX_ATTEMPTS = 5
MAX_WAIT_SECONDS = 60.0
RETRY_STATUSES = frozenset({429, 500, 502, 503, 504})
RATE_LIMIT_REASONS = frozenset({"userRateLimitExceeded", "rateLimitExceeded"})

Sleep = Callable[[float], Awaitable[None]]
Params = Mapping[str, str | int]


class CredentialsRevokedError(InvalidInputError):
    """The provider no longer accepts the stored authorization; reconnect the source."""

    code = "credentials_revoked"


class FolderNotFoundError(InvalidInputError):
    """The folder does not exist or the connected account cannot read it."""

    code = "folder_not_found"


class ProviderRefusedError(InvalidInputError):
    """The provider refused a request that a retry will not fix."""

    code = "provider_refused"


class CursorExpiredError(Exception):
    """The provider no longer accepts the change cursor; a full scan is needed."""


class TokenSource(Protocol):
    """Gives a valid access token for one connected account."""

    async def access_token(self, *, renew: bool = False) -> str:
        """Return a cached token, or a new one when renew is set or the cache is empty."""
        ...


class ProviderHttp:
    """HTTP calls to a provider that wait out throttling and retry server errors."""

    def __init__(self, client: httpx.AsyncClient, sleep: Sleep = asyncio.sleep) -> None:
        self._client = client
        self._sleep = sleep

    async def post_form(self, url: str, form: Mapping[str, str]) -> httpx.Response:
        """Post a form to a token or revoke endpoint."""
        return await self.send(lambda: self._client.build_request("POST", url, data=form))

    async def send(
        self, build: Callable[[], httpx.Request], *, stream: bool = False
    ) -> httpx.Response:
        """Send a request, retrying throttled and failed attempts with the provider's delay."""
        attempt = 0
        while True:
            attempt += 1
            try:
                response = await self._client.send(build(), stream=stream)
            except httpx.HTTPError as exc:
                if attempt >= MAX_ATTEMPTS:
                    raise StorageUnavailableError("The provider cannot be reached") from exc
                await self._sleep(_backoff(attempt))
                continue
            if attempt >= MAX_ATTEMPTS or not await _retryable(response):
                return response
            await response.aclose()
            await self._sleep(_delay(response, attempt))


class AuthorizedApi:
    """Read-only calls to a provider API with the account's access token."""

    def __init__(self, http: ProviderHttp, client: httpx.AsyncClient, tokens: TokenSource) -> None:
        self._http = http
        self._client = client
        self._tokens = tokens

    async def get(self, url: str, params: Params | None = None) -> httpx.Response:
        """Send a GET request, renewing the access token once when it is refused."""
        response = await self._get(url, params, renew=False)
        if response.status_code == httpx.codes.UNAUTHORIZED:
            response = await self._get(url, params, renew=True)
            if response.status_code == httpx.codes.UNAUTHORIZED:
                raise CredentialsRevokedError
        return response

    async def get_json(self, url: str, params: Params | None = None) -> dict[str, Any]:
        """Return a JSON document; missing or forbidden items raise not found."""
        return json_body(await self.get(url, params))

    @asynccontextmanager
    async def stream(
        self, url: str, params: Params | None = None, headers: Mapping[str, str] | None = None
    ) -> AsyncIterator[httpx.Response]:
        """Open a streamed GET response with the access token."""
        response = await self._send(url, params, headers, renew=False, stream=True)
        if response.status_code == httpx.codes.UNAUTHORIZED:
            await response.aclose()
            response = await self._send(url, params, headers, renew=True, stream=True)
        try:
            yield response
        finally:
            await response.aclose()

    @asynccontextmanager
    async def stream_unauthorized(
        self, url: str, headers: Mapping[str, str] | None = None
    ) -> AsyncIterator[httpx.Response]:
        """Open a streamed GET to a pre-authenticated address without the access token."""
        response = await self._http.send(
            lambda: self._client.build_request("GET", url, headers=headers), stream=True
        )
        try:
            yield response
        finally:
            await response.aclose()

    async def _get(self, url: str, params: Params | None, *, renew: bool) -> httpx.Response:
        """Send one GET request with a cached or renewed token."""
        return await self._send(url, params, None, renew=renew, stream=False)

    async def _send(
        self,
        url: str,
        params: Params | None,
        headers: Mapping[str, str] | None,
        *,
        renew: bool,
        stream: bool,
    ) -> httpx.Response:
        """Build and send a GET request with the bearer token."""
        token = await self._tokens.access_token(renew=renew)
        merged = {**(headers or {}), "Authorization": f"Bearer {token}"}
        return await self._http.send(
            lambda: self._client.build_request("GET", url, params=params, headers=merged),
            stream=stream,
        )


def check_status(response: httpx.Response) -> None:
    """Raise the error that matches an unsuccessful response."""
    status = response.status_code
    if status in (httpx.codes.FORBIDDEN, httpx.codes.NOT_FOUND):
        raise ObjectNotFoundError("The provider item is not available")
    if status == httpx.codes.UNAUTHORIZED:
        raise CredentialsRevokedError
    if status in RETRY_STATUSES:
        raise StorageUnavailableError("The provider is not available")
    if status not in (httpx.codes.OK, httpx.codes.PARTIAL_CONTENT):
        raise ProviderRefusedError


def json_body(response: httpx.Response) -> dict[str, Any]:
    """Return the JSON object of a successful response or raise the matching error."""
    check_status(response)
    try:
        document = response.json()
    except ValueError as exc:
        raise StorageUnavailableError("The provider returned an unexpected response") from exc
    if not isinstance(document, dict):
        raise StorageUnavailableError("The provider returned an unexpected response")
    return document


def range_header(byte_range: ByteRange | None) -> dict[str, str]:
    """Return the Range header for a byte range, or no header."""
    if byte_range is None:
        return {}
    end = "" if byte_range.end is None else str(byte_range.end)
    return {"Range": f"bytes={byte_range.start}-{end}"}


async def ranged_body(
    response: httpx.Response, byte_range: ByteRange | None
) -> AsyncIterator[bytes]:
    """Yield the requested bytes, cutting them out when the provider sent the whole file."""
    check_status(response)
    chunks = response.aiter_bytes(STREAM_CHUNK_BYTES)
    if byte_range is None or response.status_code == httpx.codes.PARTIAL_CONTENT:
        async for chunk in chunks:
            yield chunk
        return
    position, end = 0, byte_range.end
    async for chunk in chunks:
        start = max(byte_range.start - position, 0)
        stop = len(chunk) if end is None else min(len(chunk), end + 1 - position)
        if start < stop:
            yield chunk[start:stop]
        position += len(chunk)
        if end is not None and position > end:
            return


async def _retryable(response: httpx.Response) -> bool:
    """Tell whether the response asks the client to try again later."""
    if response.status_code in RETRY_STATUSES:
        return True
    if response.status_code != httpx.codes.FORBIDDEN:
        return False
    await response.aread()
    try:
        errors = response.json().get("error", {}).get("errors", [])
    except (ValueError, AttributeError):
        return False
    return any(
        isinstance(item, dict) and item.get("reason") in RATE_LIMIT_REASONS for item in errors
    )


def _delay(response: httpx.Response, attempt: int) -> float:
    """Return the wait the provider asked for in Retry-After, or an exponential backoff."""
    value = response.headers.get("Retry-After", "").strip()
    if value.isdigit():
        return min(float(value), MAX_WAIT_SECONDS)
    if value:
        try:
            moment = email.utils.parsedate_to_datetime(value)
        except (TypeError, ValueError):
            return _backoff(attempt)
        return min(max(moment.timestamp() - time.time(), 0.0), MAX_WAIT_SECONDS)
    return _backoff(attempt)


def _backoff(attempt: int) -> float:
    """Return 1, 2, 4... seconds, at most the maximum wait."""
    return min(float(2 ** (attempt - 1)), MAX_WAIT_SECONDS)
