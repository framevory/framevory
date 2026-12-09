from datetime import datetime
from decimal import Decimal
from typing import Self

from pydantic import Field, model_validator

from framevory.quotas.models import DEFAULT_WARN_PERCENT
from framevory.quotas.service import MeterName, MeterState
from framevory_api.schemas import ApiModel

MAX_BYTES = 2**63 - 1
MAX_MONTHLY_COUNT = 2_000_000_000


class QuotasIn(ApiModel):
    """Limits of an organization; leave a value out or null for no limit."""

    storage_bytes: int | None = Field(default=None, ge=0, le=MAX_BYTES)
    images_per_month: int | None = Field(default=None, ge=0, le=MAX_MONTHLY_COUNT)
    video_minutes_per_month: int | None = Field(default=None, ge=0, le=MAX_MONTHLY_COUNT)
    ai_cost_per_month: Decimal | None = Field(default=None, ge=0, max_digits=18, decimal_places=2)
    ai_currency: str | None = Field(default=None, pattern=r"^[A-Z]{3}$")
    warn_percent: int = Field(default=DEFAULT_WARN_PERCENT, ge=1, le=100)

    @model_validator(mode="after")
    def check_currency(self) -> Self:
        """Require a currency with an AI cost limit, and only then."""
        if (self.ai_cost_per_month is None) != (self.ai_currency is None):
            raise ValueError("ai_cost_per_month and ai_currency go together")
        return self


class QuotasOut(ApiModel):
    """The limits of an organization; null means no limit."""

    storage_bytes: int | None
    images_per_month: int | None
    video_minutes_per_month: int | None
    ai_cost_per_month: Decimal | None
    ai_currency: str | None
    warn_percent: int


class MeterOut(ApiModel):
    """One limit with its use in the current month, or now for storage."""

    name: MeterName
    used: float
    limit: float
    percent: int
    state: MeterState


class QuotaStatusOut(ApiModel):
    """Limits, use since the start of the UTC month and meters of an organization."""

    quotas: QuotasOut
    period_start: datetime
    stored_bytes: int
    reserved_bytes: int
    images: int
    video_seconds: int
    ai_cost: dict[str, Decimal]
    meters: list[MeterOut]
