class DomainError(Exception):
    """Base class for errors that map to a stable error code."""

    code = "error"

    def __init__(self, detail: str | None = None, *, code: str | None = None) -> None:
        super().__init__(detail or self.__class__.__doc__ or "")
        self.detail = detail
        if code is not None:
            self.code = code


class AuthenticationError(DomainError):
    """The request is not authenticated or the credentials are wrong."""

    code = "not_authenticated"


class PermissionDeniedError(DomainError):
    """The authenticated user is not allowed to perform this action."""

    code = "forbidden"


class NotFoundError(DomainError):
    """The resource does not exist or is not visible to the caller."""

    code = "not_found"


class ConflictError(DomainError):
    """The request conflicts with the current state of the resource."""

    code = "conflict"


class InvalidInputError(DomainError):
    """The request is well-formed but its values are not acceptable."""

    code = "invalid_input"


class RateLimitedError(DomainError):
    """Too many attempts; the caller must wait before retrying."""

    code = "rate_limited"

    def __init__(self, retry_after_seconds: int) -> None:
        super().__init__("Too many attempts. Try again later.")
        self.retry_after_seconds = retry_after_seconds


class ServiceUnavailableError(DomainError):
    """A dependency such as storage cannot serve the request now."""

    code = "service_unavailable"


class BadGatewayError(DomainError):
    """An upstream service such as an AI provider refused or garbled the request."""

    code = "bad_gateway"
