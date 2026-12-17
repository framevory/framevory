from dataclasses import asdict, dataclass, field
from datetime import datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID

from sqlalchemy import select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from framevory.audit.models import AuditResult
from framevory.audit.service import AuditEntry, AuditLog
from framevory.common.clock import utcnow
from framevory.common.errors import NotFoundError
from framevory.db.context import set_request_context, set_worker_context
from framevory.jobs.models import Job
from framevory.orgs.access import OrganizationSuspendedError, is_suspended
from framevory.orgs.models import Organization
from framevory.quotas.errors import AiQuotaExceededError, QuotaExceededError
from framevory.quotas.models import DEFAULT_WARN_PERCENT, OrganizationQuota, UsageEntry, UsageKind

QUOTA_LOCK_KEY = 7_270_003  # arbitrary advisory lock id reserved for quota reservations
SECONDS_PER_MINUTE = 60
RELEASE_SUFFIX = ":release"

type MeterName = Literal["storage", "images", "video_minutes", "ai_cost"]
type MeterState = Literal["ok", "warning", "exceeded"]
_LOCK = text("SELECT pg_advisory_xact_lock(:key, hashtext(:tenant))")
_USAGE = text(
    "SELECT stored_bytes, reserved_bytes, images, video_seconds"
    " FROM organization_usage(:tenant, :since)"
)
_AI_COST = text("SELECT currency, cost FROM organization_ai_cost(:tenant, :since)")
_SNAPSHOTS = text("SELECT record_storage_snapshots(:day)")


@dataclass(frozen=True)
class Quotas:
    """The limits that apply to an organization."""

    storage_bytes: int | None = None
    images_per_month: int | None = None
    video_minutes_per_month: int | None = None
    ai_cost_per_month: Decimal | None = None
    ai_currency: str | None = None
    warn_percent: int = DEFAULT_WARN_PERCENT

    @classmethod
    def of(cls, row: OrganizationQuota | None) -> "Quotas":
        """Return the limits of a stored row, or no limits."""
        if row is None:
            return cls()
        return cls(
            storage_bytes=row.storage_bytes,
            images_per_month=row.images_per_month,
            video_minutes_per_month=row.video_minutes_per_month,
            ai_cost_per_month=row.ai_cost_per_month,
            ai_currency=row.ai_currency,
            warn_percent=row.warn_percent,
        )


@dataclass(frozen=True)
class Usage:
    """What an organization stores now and used since the start of the month."""

    period_start: datetime
    stored_bytes: int
    reserved_bytes: int
    images: int
    video_seconds: int
    ai_cost: dict[str, Decimal] = field(default_factory=dict)


@dataclass(frozen=True)
class Meter:
    """One limit with its use, for alerts."""

    name: MeterName
    used: Decimal
    limit: Decimal
    warn_percent: int

    @property
    def percent(self) -> int:
        """Return the share of the limit in use, in whole percent."""
        if self.limit == 0:
            return 100
        return int(self.used * 100 / self.limit)

    @property
    def state(self) -> MeterState:
        """Return ok, warning from the alert threshold on, or exceeded at the limit."""
        if self.used >= self.limit:
            return "exceeded"
        return "warning" if self.percent >= self.warn_percent else "ok"


@dataclass(frozen=True)
class QuotaStatus:
    """The limits, the use and the meters of an organization."""

    quotas: Quotas
    usage: Usage
    meters: list[Meter]


def month_start(now: datetime) -> datetime:
    """Return the start of the UTC calendar month of a time."""
    return now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)


def meters(quotas: Quotas, usage: Usage) -> list[Meter]:
    """Return a meter for each limit that is set."""
    limits: list[tuple[MeterName, Decimal, int | Decimal | None]] = [
        ("storage", Decimal(usage.stored_bytes), quotas.storage_bytes),
        ("images", Decimal(usage.images), quotas.images_per_month),
        (
            "video_minutes",
            Decimal(usage.video_seconds) / SECONDS_PER_MINUTE,
            quotas.video_minutes_per_month,
        ),
    ]
    if quotas.ai_currency is not None:
        cost = usage.ai_cost.get(quotas.ai_currency, Decimal(0))
        limits.append(("ai_cost", cost, quotas.ai_cost_per_month))
    return [
        Meter(name, used, Decimal(limit), quotas.warn_percent)
        for name, used, limit in limits
        if limit is not None
    ]


class QuotaService:
    """Organization limits, the usage ledger and the checks that enforce the limits."""

    def __init__(self, audit: AuditLog) -> None:
        self._audit = audit

    async def quotas(self, db: AsyncSession, tenant_id: UUID) -> Quotas:
        """Return the limits of an organization."""
        return Quotas.of(await db.get(OrganizationQuota, tenant_id, populate_existing=True))

    async def usage(self, db: AsyncSession, tenant_id: UUID, now: datetime | None = None) -> Usage:
        """Return the stored bytes now and the metered use of the current month."""
        since = month_start(now or utcnow())
        values = {"tenant": tenant_id, "since": since}
        row = (await db.execute(_USAGE, values)).one_or_none()
        stored, reserved, images, seconds = row if row is not None else (0, 0, 0, 0)
        priced = (await db.execute(_AI_COST, values)).all()
        costs: dict[str, Decimal] = {entry.currency: entry.cost for entry in priced}
        return Usage(since, stored, reserved, images, seconds, costs)

    async def status(self, db: AsyncSession, tenant_id: UUID) -> QuotaStatus:
        """Return the limits, the use and the meters of an organization."""
        if await db.get(Organization, tenant_id) is None:
            raise NotFoundError("Organization not found")
        quotas = await self.quotas(db, tenant_id)
        usage = await self.usage(db, tenant_id)
        return QuotaStatus(quotas, usage, meters(quotas, usage))

    async def set_quotas(
        self, db: AsyncSession, actor_id: UUID | None, tenant_id: UUID, limits: Quotas
    ) -> QuotaStatus:
        """Replace the limits of an organization; instance admins only, checked by the caller."""
        if await db.get(Organization, tenant_id) is None:
            raise NotFoundError("Organization not found")
        values = asdict(limits) | {"updated_by": actor_id, "updated_at": utcnow()}
        statement = insert(OrganizationQuota).values(tenant_id=tenant_id, **values)
        await db.execute(
            statement.on_conflict_do_update(
                index_elements=[OrganizationQuota.tenant_id], set_=values
            )
        )
        await self._audit.record(
            db,
            AuditEntry(
                action="quota.update",
                result=AuditResult.SUCCESS,
                actor_user_id=actor_id,
                target_type="organization",
                target_id=str(tenant_id),
            ),
        )
        await db.flush()
        return await self.status(db, tenant_id)

    async def reserve_upload(self, db: AsyncSession, tenant_id: UUID, size: int) -> None:
        """Refuse a new upload that would pass the storage limit with the open uploads."""
        limit = (await self.quotas(db, tenant_id)).storage_bytes
        if limit is None:
            return
        await self._lock(db, tenant_id)
        usage = await self.usage(db, tenant_id)
        if usage.stored_bytes + usage.reserved_bytes + size > limit:
            raise QuotaExceededError("storage")

    async def reserve_image(self, db: AsyncSession, tenant_id: UUID, key: str) -> None:
        """Count one image for indexing, or refuse it when the monthly limit is reached."""
        if await self._exists(db, tenant_id, UsageKind.IMAGE_INDEXED, key):
            return
        limit = (await self.quotas(db, tenant_id)).images_per_month
        if limit is not None:
            await self._lock(db, tenant_id)
            if (await self.usage(db, tenant_id)).images >= limit:
                raise QuotaExceededError("image")
        await self.record(db, tenant_id, UsageKind.IMAGE_INDEXED, 1, key)

    async def release_image(self, db: AsyncSession, tenant_id: UUID, key: str) -> None:
        """Give back the image counted under a key when its indexing failed."""
        if await self._exists(db, tenant_id, UsageKind.IMAGE_INDEXED, key):
            await self.record(db, tenant_id, UsageKind.IMAGE_INDEXED, -1, key + RELEASE_SUFFIX)

    async def check_video(self, db: AsyncSession, tenant_id: UUID) -> None:
        """Refuse to start a video when the monthly video minutes are used up."""
        limit = (await self.quotas(db, tenant_id)).video_minutes_per_month
        if limit is not None:
            used = (await self.usage(db, tenant_id)).video_seconds
            if used >= limit * SECONDS_PER_MINUTE:
                raise QuotaExceededError("video minutes")

    async def check_ai(self, db: AsyncSession, tenant_id: UUID) -> None:
        """Refuse an AI request when the monthly AI cost reached its limit."""
        quotas = await self.quotas(db, tenant_id)
        if quotas.ai_cost_per_month is None or quotas.ai_currency is None:
            return
        cost = (await self.usage(db, tenant_id)).ai_cost.get(quotas.ai_currency, Decimal(0))
        if cost >= quotas.ai_cost_per_month:
            raise AiQuotaExceededError

    async def record(
        self, db: AsyncSession, tenant_id: UUID, kind: UsageKind, quantity: int, key: str
    ) -> None:
        """Add a usage entry once per organization, kind and key."""
        statement = insert(UsageEntry).values(
            tenant_id=tenant_id, kind=kind, quantity=quantity, key=key
        )
        await db.execute(statement.on_conflict_do_nothing())

    async def record_egress(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        tenant_id: UUID,
        size: int,
        key: str,
    ) -> None:
        """Meter the bytes of originals sent to a client, in a transaction of its own."""
        if size <= 0:
            return
        async with session_factory() as db, db.begin():
            await set_request_context(db, tenant_id=tenant_id)
            await self.record(db, tenant_id, UsageKind.EGRESS_BYTES, size, key)

    @staticmethod
    async def _lock(db: AsyncSession, tenant_id: UUID) -> None:
        """Serialize the quota checks of one organization until the transaction ends."""
        await db.execute(_LOCK, {"key": QUOTA_LOCK_KEY, "tenant": str(tenant_id)})

    @staticmethod
    async def _exists(db: AsyncSession, tenant_id: UUID, kind: UsageKind, key: str) -> bool:
        """Tell whether a usage entry with this key exists."""
        found = await db.scalar(
            select(UsageEntry.id).where(
                UsageEntry.tenant_id == tenant_id, UsageEntry.kind == kind, UsageEntry.key == key
            )
        )
        return found is not None


class StorageSnapshots:
    """Record the stored bytes of every organization once per UTC day."""

    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._session_factory = session_factory

    async def __call__(self, job: Job) -> None:
        """Add today's snapshot for organizations that do not have one yet."""
        async with self._session_factory() as db, db.begin():
            await set_worker_context(db)
            await db.execute(_SNAPSHOTS, {"day": utcnow().date()})


class QuotaBudget:
    """The AI gateway's check of suspension and of the monthly AI cost limit."""

    def __init__(
        self, session_factory: async_sessionmaker[AsyncSession], quotas: QuotaService
    ) -> None:
        self._session_factory = session_factory
        self._quotas = quotas

    async def check(self, tenant_id: UUID) -> None:
        """Raise when the organization is suspended or used its AI allowance."""
        async with self._session_factory() as db, db.begin():
            await set_request_context(db, tenant_id=tenant_id)
            if await is_suspended(db, tenant_id):
                raise OrganizationSuspendedError("The organization is suspended")
            await self._quotas.check_ai(db, tenant_id)
