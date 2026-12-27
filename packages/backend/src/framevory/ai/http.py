from typing import Any

import httpx

from framevory.ai.errors import AiProviderError, AiUnavailableError

RETRYABLE_STATUS = frozenset({408, 425, 500, 502, 503, 504, 529})
MAX_DETAIL_CHARS = 300
MAX_RETRY_AFTER_SECONDS = 60.0


def provider_message(response: httpx.Response) -> str:
    """Return the provider's own error message, shortened; it may help an admin."""
    try:
        body = response.json()
    except ValueError:
        return f"HTTP {response.status_code}"
    error = body.get("error") if isinstance(body, dict) else None
    if isinstance(error, dict):
        message = error.get("message")
    elif isinstance(error, str):
        message = error
    else:
        message = None
    text = message if isinstance(message, str) and message else f"HTTP {response.status_code}"
    return text[:MAX_DETAIL_CHARS]


def retry_after(response: httpx.Response) -> float | None:
    """Read a Retry-After header given in seconds."""
    value = response.headers.get("retry-after")
    try:
        seconds = float(value) if value is not None else None
    except ValueError:
        return None
    return None if seconds is None else min(max(seconds, 0.0), MAX_RETRY_AFTER_SECONDS)


def raise_for_status(response: httpx.Response) -> None:
    """Map an unsuccessful provider response to a retryable or a permanent error."""
    status = response.status_code
    if status < 400:
        return
    detail = provider_message(response)
    if status == 429:
        raise AiUnavailableError(detail, code="ai_rate_limited", retry_after=retry_after(response))
    if status in RETRYABLE_STATUS:
        raise AiUnavailableError(detail, retry_after=retry_after(response))
    if status in (401, 403):
        raise AiProviderError(detail, code="ai_auth_failed")
    raise AiProviderError(detail)


class ProviderClient:
    """Send requests to a provider and turn transport failures into gateway errors."""

    def __init__(self, http: httpx.AsyncClient) -> None:
        self._http = http

    async def get_json(
        self,
        url: str,
        *,
        headers: dict[str, str],
        params: dict[str, str] | None = None,
        timeout_seconds: float,
    ) -> Any:
        """GET a JSON value, which can be an object or a list."""
        return await self._send(
            self._http.build_request(
                "GET", url, params=params, headers=headers, timeout=timeout_seconds
            )
        )

    async def post_json(
        self, url: str, body: dict[str, Any], *, headers: dict[str, str], timeout_seconds: float
    ) -> dict[str, Any]:
        """POST a JSON body and return the JSON object that the provider sends back."""
        return await self._send_for_object(
            self._http.build_request(
                "POST", url, json=body, headers=headers, timeout=timeout_seconds
            )
        )

    async def post_form(
        self,
        url: str,
        data: dict[str, Any],
        files: dict[str, tuple[str, bytes, str]],
        *,
        headers: dict[str, str],
        timeout_seconds: float,
    ) -> dict[str, Any]:
        """POST a multipart form and return the JSON object that the provider sends back."""
        return await self._send_for_object(
            self._http.build_request(
                "POST", url, data=data, files=files, headers=headers, timeout=timeout_seconds
            )
        )

    async def _send_for_object(self, request: httpx.Request) -> dict[str, Any]:
        """Send one request and require a JSON object."""
        body = await self._send(request)
        if not isinstance(body, dict):
            raise AiProviderError(
                "The provider returned an unexpected body", code="ai_invalid_output"
            )
        return body

    async def _send(self, request: httpx.Request) -> Any:
        """Send one request without following redirects and return the JSON value."""
        try:
            response = await self._http.send(request, follow_redirects=False)
        except httpx.TimeoutException as exc:
            raise AiUnavailableError(
                "The provider did not answer in time", code="ai_timeout"
            ) from exc
        except httpx.TransportError as exc:
            raise AiUnavailableError("The provider cannot be reached") from exc
        raise_for_status(response)
        try:
            return response.json()
        except ValueError as exc:
            raise AiProviderError(
                "The provider did not return JSON", code="ai_invalid_output"
            ) from exc
