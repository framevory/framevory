from framevory.common.errors import DomainError


class QuotaExceededError(DomainError):
    """The organization reached a limit that the instance admin set."""

    code = "quota_exceeded"

    def __init__(self, quota: str, *, code: str | None = None) -> None:
        super().__init__(f"The organization reached its {quota} limit", code=code)
        self.quota = quota


class AiQuotaExceededError(QuotaExceededError):
    """The organization used its monthly AI allowance."""

    code = "ai_quota_exceeded"

    def __init__(self) -> None:
        super().__init__("AI cost")
