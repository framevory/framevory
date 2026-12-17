from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal

from sqlalchemy import func, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from framevory.ai.models import UsageEvent
from framevory.assets.models import AssetStatus
from framevory.audit.models import AuditResult
from framevory.audit.service import AuditEntry, AuditLog
from framevory.common.clock import utcnow
from framevory.common.errors import ConflictError, InvalidInputError, NotFoundError
from framevory.common.ids import uuid7
from framevory.db.context import set_request_context
from framevory.jobs.service import JobQueue, JobRequest
from framevory.media.queueing import enqueue_unindexed
from framevory.orgs.invitations import InvitationService, IssuedInvitation
from framevory.orgs.models import Membership, Organization, Role
from framevory.orgs.service import SLUG_PATTERN
from framevory.provisioning.models import ServiceToken
from framevory.quotas.models import UsageEntry
from framevory.quotas.service import Quotas, QuotaService, QuotaStatus
from framevory.shares.models import Share

PROVISION_LOCK_KEY = 7_270_004  # arbitrary advisory lock id reserved for provisioning
MAX_USAGE_DAYS = 366
SUSPENDED_CODE = "organization_suspended"
PURGE_KIND = "organization.purge"
PURGE_ATTEMPTS = 20  # a purge waits for running jobs of the organization to stop
_LOCK = text("SELECT pg_advisory_xact_lock(:key, hashtext(:slug))")


@dataclass(frozen=True)
class ProvisionRequest:
    """The organization a control plane wants; quotas None keeps the current limits."""

    name: str
    owner_email: str
    quotas: Quotas | None = None


@dataclass(frozen=True)
class Provisioned:
    """The organization after a provisioning call, with the owner invitation when created."""

    organization: Organization
    created: bool
    invitation: IssuedInvitation | None


@dataclass(frozen=True)
class OrganizationState:
    """What a control plane needs to know about one organization."""

    organization: Organization
    member_count: int
    quota: QuotaStatus


@dataclass(frozen=True)
class DailyUsage:
    """Metered amounts per UTC day, for billing."""

    since: date
    until: date
    amounts: list[tuple[date, str, int]]
    ai_cost: list[tuple[date, str, Decimal]]


class ProvisioningService:
    """Organization lifecycle for a control plane that holds a provisioning token."""

    def __init__(
        self,
        invitations: InvitationService,
        quotas: QuotaService,
        jobs: JobQueue,
        audit: AuditLog,
    ) -> None:
        self._invitations = invitations
        self._quotas = quotas
        self._jobs = jobs
        self._audit = audit

    async def provision(
        self, db: AsyncSession, token: ServiceToken, slug: str, request: ProvisionRequest
    ) -> Provisioned:
        """Create the organization once with an owner invitation, or update its name and limits."""
        if not SLUG_PATTERN.fullmatch(slug):
            raise InvalidInputError(
                "Use lowercase letters, digits and hyphens for the slug", code="invalid_slug"
            )
        await set_request_context(db, instance_admin=True)
        await db.execute(_LOCK, {"key": PROVISION_LOCK_KEY, "slug": slug})
        organization = await db.scalar(select(Organization).where(Organization.slug == slug))
        invitation = None
        created = organization is None
        if organization is None:
            organization = Organization(id=uuid7(), name=request.name.strip(), slug=slug)
            db.add(organization)
            await db.flush()
            await self._bind(db, organization)
            invitation = await self._invitations.issue(
                db, organization.id, None, request.owner_email, Role.ADMIN
            )
        else:
            if organization.deleted_at is not None:
                raise _deleting()
            await self._bind(db, organization)
            organization.name = request.name.strip()
        if request.quotas is not None:
            await self._quotas.set_quotas(db, None, organization.id, request.quotas)
        action = "organization.create" if created else "organization.update"
        await self._record(db, token, f"provisioning.{action}", organization)
        await db.flush()
        await db.refresh(organization)
        return Provisioned(organization, created, invitation)

    async def invite_owner(
        self, db: AsyncSession, token: ServiceToken, slug: str, email: str
    ) -> IssuedInvitation:
        """Send a new admin invitation; earlier pending invitations of the address end."""
        organization = await self.find(db, slug)
        issued = await self._invitations.issue(db, organization.id, None, email, Role.ADMIN)
        await self._record(db, token, "provisioning.owner_invitation", organization)
        return issued

    async def state(self, db: AsyncSession, slug: str) -> OrganizationState:
        """Return the organization, its member count, its limits and its use."""
        organization = await self.find(db, slug, deleting=True)
        members = await db.scalar(
            select(func.count())
            .select_from(Membership)
            .where(Membership.tenant_id == organization.id)
        )
        quota = await self._quotas.status(db, organization.id)
        return OrganizationState(organization, members or 0, quota)

    async def daily_usage(
        self, db: AsyncSession, slug: str, since: date, until: date
    ) -> DailyUsage:
        """Return metered amounts and priced AI cost per UTC day from since to until, inclusive."""
        if until < since or (until - since).days >= MAX_USAGE_DAYS:
            raise InvalidInputError(
                "Ask for 1 to 366 days, with since before until", code="invalid_range"
            )
        organization = await self.find(db, slug)
        start = datetime.combine(since, time.min, tzinfo=UTC)
        end = datetime.combine(until + timedelta(days=1), time.min, tzinfo=UTC)
        day = func.date(func.timezone("UTC", UsageEntry.occurred_at))
        amounts = await db.execute(
            select(day, UsageEntry.kind, func.sum(UsageEntry.quantity))
            .where(
                UsageEntry.tenant_id == organization.id,
                UsageEntry.occurred_at >= start,
                UsageEntry.occurred_at < end,
            )
            .group_by(day, UsageEntry.kind)
            .order_by(day, UsageEntry.kind)
        )
        ai_day = func.date(func.timezone("UTC", UsageEvent.created_at))
        costs = await db.execute(
            select(ai_day, UsageEvent.currency, func.sum(UsageEvent.estimated_cost))
            .where(
                UsageEvent.tenant_id == organization.id,
                UsageEvent.created_at >= start,
                UsageEvent.created_at < end,
                UsageEvent.estimated_cost.is_not(None),
                UsageEvent.currency.is_not(None),
            )
            .group_by(ai_day, UsageEvent.currency)
            .order_by(ai_day, UsageEvent.currency)
        )
        return DailyUsage(
            since,
            until,
            [(row[0], str(row[1]), int(row[2])) for row in amounts.all()],
            [(row[0], str(row[1]), Decimal(row[2])) for row in costs.all()],
        )

    async def suspend(self, db: AsyncSession, token: ServiceToken, slug: str) -> Organization:
        """Stop uploads, syncs, indexing, AI requests and new shares; reading stays open."""
        organization = await self.find(db, slug)
        if organization.suspended_at is None:
            organization.suspended_at = utcnow()
            await self._record(db, token, "provisioning.organization.suspend", organization)
        return organization

    async def resume(self, db: AsyncSession, token: ServiceToken, slug: str) -> Organization:
        """End a suspension and index again the assets that failed because of it."""
        organization = await self.find(db, slug)
        if organization.suspended_at is not None:
            organization.suspended_at = None
            await enqueue_unindexed(
                db,
                self._jobs,
                organization.id,
                statuses=(AssetStatus.FAILED,),
                error_codes=(SUSPENDED_CODE,),
            )
            await self._record(db, token, "provisioning.organization.resume", organization)
        return organization

    async def delete(
        self, db: AsyncSession, token: ServiceToken, slug: str, confirm: str
    ) -> Organization:
        """Mark a suspended organization for deletion and queue the purge of its data."""
        organization = await self.find(db, slug, deleting=True)
        if confirm != slug:
            raise InvalidInputError("Confirm with the slug", code="confirmation_mismatch")
        if organization.suspended_at is None:
            raise ConflictError("Suspend the organization first", code="organization_not_suspended")
        if organization.deleted_at is None:
            organization.deleted_at = utcnow()
            await db.execute(
                update(Share)
                .where(Share.tenant_id == organization.id, Share.revoked_at.is_(None))
                .values(revoked_at=organization.deleted_at)
            )
            await self._record(db, token, "provisioning.organization.delete", organization)
        await self._jobs.enqueue(
            db,
            JobRequest(
                kind=PURGE_KIND,
                queue="maintenance",
                idempotency_key=f"purge:{organization.id}",
                tenant_id=organization.id,
                payload={"slug": organization.slug},
                max_attempts=PURGE_ATTEMPTS,
            ),
        )
        await db.flush()
        return organization

    async def find(self, db: AsyncSession, slug: str, *, deleting: bool = False) -> Organization:
        """Return the organization of a slug, locked, and bind it to the transaction.

        An organization that is being deleted is refused unless deleting is True.
        """
        await set_request_context(db, instance_admin=True)
        organization = await db.scalar(
            select(Organization).where(Organization.slug == slug).with_for_update()
        )
        if organization is None:
            raise NotFoundError("Organization not found")
        if organization.deleted_at is not None and not deleting:
            raise _deleting()
        await self._bind(db, organization)
        return organization

    @staticmethod
    async def _bind(db: AsyncSession, organization: Organization) -> None:
        """Act inside one organization with instance rights for the rest of the transaction."""
        await set_request_context(db, tenant_id=organization.id, instance_admin=True)

    async def _record(
        self, db: AsyncSession, token: ServiceToken, action: str, organization: Organization
    ) -> None:
        """Audit a provisioning change at instance level with the token name."""
        await self._audit.record(
            db,
            AuditEntry(
                action,
                AuditResult.SUCCESS,
                target_type="organization",
                target_id=str(organization.id),
                details={"token": token.name, "slug": organization.slug},
            ),
        )


def _deleting() -> ConflictError:
    """Return the error for an organization that is being deleted."""
    return ConflictError("The organization is being deleted", code="organization_deleting")
