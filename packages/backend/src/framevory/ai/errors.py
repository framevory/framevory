from framevory.common.errors import (
    BadGatewayError,
    ConflictError,
    InvalidInputError,
    PermissionDeniedError,
    ServiceUnavailableError,
)


class AiNotConfiguredError(ConflictError):
    """No provider is configured for this task."""

    code = "ai_not_configured"


class CapabilityUnsupportedError(InvalidInputError):
    """The provider adapter does not implement this task."""

    code = "ai_capability_unsupported"


class ProviderNotAllowedError(PermissionDeniedError):
    """The instance policy does not permit this provider or endpoint."""

    code = "provider_not_allowed"


class AiInputError(InvalidInputError):
    """The input is too large or in a format the provider does not accept."""

    code = "ai_input_unsupported"


class AiUnavailableError(ServiceUnavailableError):
    """The provider timed out, is overloaded or limits the request rate; a retry may succeed."""

    code = "ai_unavailable"

    def __init__(
        self,
        detail: str | None = None,
        *,
        code: str | None = None,
        retry_after: float | None = None,
    ) -> None:
        super().__init__(detail, code=code)
        self.retry_after = retry_after


class AiProviderError(BadGatewayError):
    """The provider refused the request or returned unusable output; a retry will not help."""

    code = "ai_request_rejected"
