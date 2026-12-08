import logging
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import Protocol
from uuid import UUID

from sqlalchemy import Date, case, cast, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from framevory.ai.models import ConfiguredBy, UsageEvent, UsageStatus
from framevory.ai.ports import Usage
from framevory.ai.registry import AiTask, ProviderName
from framevory.config.schema import AiPricing
from framevory.db.context import set_request_context

logger = logging.getLogger(__name__)
TOKENS_PER_MILLION = Decimal(1_000_000)


@dataclass(frozen=True)
class UsageRecord:
    """One provider call to account for; it holds counts only, never content."""

    tenant_id: UUID
    task: AiTask
    purpose: str
    provider: ProviderName
    model: str
    configured_by: ConfiguredBy
    status: UsageStatus
    usage: Usage
    latency_ms: int
    fallback: bool = False
    error_code: str | None = None
    pricing: AiPricing | None = None
    idempotency_key: str | None = None

    @property
    def estimated_cost(self) -> Decimal | None:
        """Return the cost from operator prices, when prices are configured."""
        if self.pricing is None:
            return None
        return (
            self.usage.input_tokens * self.pricing.input_per_million_tokens
            + self.usage.output_tokens * self.pricing.output_per_million_tokens
        ) / TOKENS_PER_MILLION


class UsageSink(Protocol):
    """Somewhere to account for provider calls."""

    async def record(self, record: UsageRecord) -> None:
        """Store one record."""


@dataclass(frozen=True)
class UsageTotal:
    """Usage of one task, provider and model over a period."""

    task: str
    provider: str
    model: str
    configured_by: str
    requests: int
    failures: int
    input_tokens: int
    output_tokens: int
    audio_ms: int
    estimated_cost: Decimal | None
    currency: str | None


@dataclass(frozen=True)
class DailyUsage:
    """Requests and tokens of one day."""

    day: date
    requests: int
    failures: int
    input_tokens: int
    output_tokens: int


class UsageLog:
    """Usage events, written in their own transaction so that failed callers still count."""

    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._session_factory = session_factory

    async def record(self, record: UsageRecord) -> None:
        """Insert one event; a repeated idempotency key is ignored."""
        statement = (
            insert(UsageEvent)
            .values(
                tenant_id=record.tenant_id,
                task=record.task,
                purpose=record.purpose,
                provider=record.provider,
                model=record.model,
                model_revision=record.usage.model_revision,
                configured_by=record.configured_by,
                fallback=record.fallback,
                status=record.status,
                error_code=record.error_code,
                input_tokens=record.usage.input_tokens,
                output_tokens=record.usage.output_tokens,
                audio_ms=record.usage.audio_ms,
                estimated_cost=record.estimated_cost,
                currency=record.pricing.currency if record.pricing else None,
                latency_ms=record.latency_ms,
                idempotency_key=record.idempotency_key,
            )
            .on_conflict_do_nothing(
                index_elements=[UsageEvent.tenant_id, UsageEvent.idempotency_key],
                index_where=UsageEvent.idempotency_key.is_not(None),
            )
        )
        try:
            async with self._session_factory() as db, db.begin():
                await set_request_context(db, tenant_id=record.tenant_id)
                await db.execute(statement)
        except SQLAlchemyError as exc:
            logger.warning(
                "Usage event for task %s not stored: %s", record.task, type(exc).__name__
            )

    @staticmethod
    async def totals(db: AsyncSession, tenant_id: UUID, since: datetime) -> Sequence[UsageTotal]:
        """Sum the organization's usage per task, provider and model since a time."""
        failed = case((UsageEvent.status == UsageStatus.FAILED, 1), else_=0)
        rows = await db.execute(
            select(
                UsageEvent.task,
                UsageEvent.provider,
                UsageEvent.model,
                UsageEvent.configured_by,
                func.count(),
                func.sum(failed),
                func.sum(UsageEvent.input_tokens),
                func.sum(UsageEvent.output_tokens),
                func.sum(UsageEvent.audio_ms),
                func.sum(UsageEvent.estimated_cost),
                UsageEvent.currency,
            )
            .where(UsageEvent.tenant_id == tenant_id, UsageEvent.created_at >= since)
            .group_by(
                UsageEvent.task,
                UsageEvent.provider,
                UsageEvent.model,
                UsageEvent.configured_by,
                UsageEvent.currency,
            )
            .order_by(UsageEvent.task, UsageEvent.provider, UsageEvent.model)
        )
        return [
            UsageTotal(
                task=task,
                provider=provider,
                model=model,
                configured_by=configured_by,
                requests=requests,
                failures=int(failures or 0),
                input_tokens=int(input_tokens or 0),
                output_tokens=int(output_tokens or 0),
                audio_ms=int(audio_ms or 0),
                estimated_cost=cost,
                currency=currency,
            )
            for (
                task,
                provider,
                model,
                configured_by,
                requests,
                failures,
                input_tokens,
                output_tokens,
                audio_ms,
                cost,
                currency,
            ) in rows
        ]

    @staticmethod
    async def daily(db: AsyncSession, tenant_id: UUID, since: datetime) -> Sequence[DailyUsage]:
        """Return the organization's requests and tokens per UTC day since a time."""
        day = cast(func.timezone("UTC", UsageEvent.created_at), Date)
        failed = case((UsageEvent.status == UsageStatus.FAILED, 1), else_=0)
        rows = await db.execute(
            select(
                day,
                func.count(),
                func.sum(failed),
                func.sum(UsageEvent.input_tokens),
                func.sum(UsageEvent.output_tokens),
            )
            .where(UsageEvent.tenant_id == tenant_id, UsageEvent.created_at >= since)
            .group_by(day)
            .order_by(day)
        )
        return [
            DailyUsage(day, requests, int(failures or 0), int(inputs or 0), int(outputs or 0))
            for day, requests, failures, inputs, outputs in rows
        ]
