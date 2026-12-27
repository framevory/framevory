from collections.abc import Collection, Sequence
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from sqlalchemy import ColumnElement, delete, func, select
from sqlalchemy.dialects.postgresql import distinct_on, insert
from sqlalchemy.ext.asyncio import AsyncSession

from framevory.assets.access import asset_visible
from framevory.assets.models import Asset, AssetStatus
from framevory.assets.service import AssetService
from framevory.audit.models import AuditResult
from framevory.audit.service import AuditEntry, AuditLog
from framevory.common.clock import utcnow
from framevory.common.errors import ConflictError, NotFoundError, PermissionDeniedError
from framevory.events.models import Event, EventAsset, EventOrigin, EventStatus
from framevory.events.suggest import suggest_job
from framevory.jobs.service import JobQueue
from framevory.orgs.access import OrgAccess
from framevory.orgs.models import Role

HIDDEN_STATUSES = (AssetStatus.DELETED, AssetStatus.MISSING)


@dataclass(frozen=True)
class EventSummary:
    """An event with what the member may see of it."""

    event: Event
    asset_count: int
    cover: Asset | None


def _member_assets(access: OrgAccess) -> ColumnElement[bool]:
    """Join event members to assets that the member may see."""
    return (
        (Asset.tenant_id == EventAsset.tenant_id)
        & (Asset.id == EventAsset.asset_id)
        & asset_visible(access)
        & Asset.status.not_in(HIDDEN_STATUSES)
    )


class EventService:
    """Groups of assets from one occasion; suggestions count only after a person confirms them."""

    def __init__(self, assets: AssetService, jobs: JobQueue, audit: AuditLog) -> None:
        self._assets = assets
        self._jobs = jobs
        self._audit = audit

    async def list_events(
        self, db: AsyncSession, access: OrgAccess, status: EventStatus
    ) -> list[EventSummary]:
        """Return events of a status that the member may see, newest first."""
        if status != EventStatus.CONFIRMED:
            access.require(Role.EDITOR)
        events = (
            await db.scalars(
                select(Event)
                .where(Event.tenant_id == access.tenant_id, Event.status == status)
                .order_by(Event.starts_at.desc().nulls_last(), Event.id.desc())
            )
        ).all()
        summaries = await self._summaries(db, access, events)
        return [item for item in summaries if self._shown(access, item)]

    async def summary(self, db: AsyncSession, access: OrgAccess, event_id: UUID) -> EventSummary:
        """Return one visible event with its count and cover."""
        event = await self.get(db, access, event_id)
        return (await self._summaries(db, access, [event]))[0]

    async def get(self, db: AsyncSession, access: OrgAccess, event_id: UUID) -> Event:
        """Return an event the member may see or raise not found."""
        event = await db.scalar(
            select(Event).where(Event.tenant_id == access.tenant_id, Event.id == event_id)
        )
        if event is None or (event.status != EventStatus.CONFIRMED and access.role == Role.VIEWER):
            raise NotFoundError("Event not found")
        summary = (await self._summaries(db, access, [event]))[0]
        if not self._shown(access, summary):
            raise NotFoundError("Event not found")
        return event

    async def create(
        self, db: AsyncSession, access: OrgAccess, name: str, description: str
    ) -> Event:
        """Create a confirmed event by hand; editors and admins only."""
        access.require(Role.EDITOR)
        now = utcnow()
        event = Event(
            tenant_id=access.tenant_id,
            name=name.strip(),
            description=description.strip(),
            status=EventStatus.CONFIRMED,
            origin=EventOrigin.MANUAL,
            created_by=access.user_id,
            confirmed_by=access.user_id,
            confirmed_at=now,
        )
        db.add(event)
        await db.flush()
        await self._record(db, access, "event.create", event.id)
        return event

    async def update(
        self,
        db: AsyncSession,
        access: OrgAccess,
        event_id: UUID,
        *,
        name: str | None,
        description: str | None,
    ) -> Event:
        """Rename or describe an event; editors and admins only."""
        access.require(Role.EDITOR)
        event = await self.get(db, access, event_id)
        if name is not None:
            event.name = name.strip()
        if description is not None:
            event.description = description.strip()
        await db.flush()
        await self._record(db, access, "event.update", event.id)
        return event

    async def confirm(
        self, db: AsyncSession, access: OrgAccess, event_id: UUID, name: str | None
    ) -> Event:
        """Accept a suggestion as an event, optionally with a better name."""
        event = await self._suggestion(db, access, event_id)
        event.status = EventStatus.CONFIRMED
        event.confirmed_by = access.user_id
        event.confirmed_at = utcnow()
        event.fingerprint = None
        if name is not None:
            event.name = name.strip()
        await db.flush()
        await self._record(db, access, "event.confirm", event.id)
        return event

    async def dismiss(self, db: AsyncSession, access: OrgAccess, event_id: UUID) -> Event:
        """Reject a suggestion; its assets are not suggested again."""
        event = await self._suggestion(db, access, event_id)
        event.status = EventStatus.DISMISSED
        event.fingerprint = None
        await db.flush()
        await self._record(db, access, "event.dismiss", event.id)
        return event

    async def delete(self, db: AsyncSession, access: OrgAccess, event_id: UUID) -> None:
        """Delete an event; its creator and admins only. Its assets stay in the library."""
        access.require(Role.EDITOR)
        event = await self.get(db, access, event_id)
        if access.role != Role.ADMIN and event.created_by != access.user_id:
            raise PermissionDeniedError("Only its creator or an admin can delete this event")
        await db.delete(event)
        await self._record(db, access, "event.delete", event_id)

    async def list_assets(
        self,
        db: AsyncSession,
        access: OrgAccess,
        event_id: UUID,
        *,
        limit: int,
        before: UUID | None = None,
    ) -> Sequence[Asset]:
        """Return the visible assets of an event, newest first."""
        await self.get(db, access, event_id)
        statement = (
            select(Asset)
            .join(EventAsset, _member_assets(access))
            .where(EventAsset.tenant_id == access.tenant_id, EventAsset.event_id == event_id)
            .order_by(Asset.id.desc())
            .limit(limit)
        )
        if before is not None:
            statement = statement.where(Asset.id < before)
        return (await db.scalars(statement)).all()

    async def add_asset(
        self, db: AsyncSession, access: OrgAccess, event_id: UUID, asset_id: UUID
    ) -> None:
        """Put a visible asset in a confirmed event; editors and admins only."""
        event = await self._confirmed(db, access, event_id)
        asset = await self._assets.get(db, access, asset_id)
        added = await db.scalar(
            insert(EventAsset)
            .values(tenant_id=access.tenant_id, event_id=event.id, asset_id=asset.id)
            .on_conflict_do_nothing()
            .returning(EventAsset.asset_id)
        )
        if added is not None:
            await self._update_dates(db, event)
            await self._record(db, access, "event.asset_add", event.id, {"asset_id": str(asset_id)})

    async def remove_assets(
        self, db: AsyncSession, access: OrgAccess, event_id: UUID, asset_ids: Collection[UUID]
    ) -> None:
        """Take visible assets out of a confirmed event; editors and admins only."""
        event = await self._confirmed(db, access, event_id)
        assets = await self._assets.get_many(db, access, asset_ids)
        removed = await db.scalars(
            delete(EventAsset)
            .where(
                EventAsset.tenant_id == access.tenant_id,
                EventAsset.event_id == event.id,
                EventAsset.asset_id.in_([asset.id for asset in assets]),
            )
            .returning(EventAsset.asset_id)
        )
        gone = removed.all()
        if not gone:
            raise NotFoundError("The assets are not in this event")
        await self._update_dates(db, event)
        for asset_id in gone:
            await self._record(
                db, access, "event.asset_remove", event.id, {"asset_id": str(asset_id)}
            )

    async def request_suggestions(self, db: AsyncSession, access: OrgAccess) -> None:
        """Queue a new grouping of the organization's ungrouped assets; editors and admins."""
        access.require(Role.EDITOR)
        await self._jobs.enqueue(db, suggest_job(access.tenant_id))

    @staticmethod
    async def of_asset(db: AsyncSession, access: OrgAccess, asset_id: UUID) -> list[Event]:
        """Return the confirmed events that contain an asset."""
        return list(
            await db.scalars(
                select(Event)
                .join(
                    EventAsset,
                    (EventAsset.tenant_id == Event.tenant_id) & (EventAsset.event_id == Event.id),
                )
                .where(
                    Event.tenant_id == access.tenant_id,
                    EventAsset.asset_id == asset_id,
                    Event.status == EventStatus.CONFIRMED,
                )
                .order_by(Event.starts_at.desc().nulls_last(), Event.name)
            )
        )

    @staticmethod
    async def suggestion_count(db: AsyncSession, access: OrgAccess) -> int:
        """Count open suggestions that have at least one asset the member may see."""
        visible = (
            select(EventAsset.event_id)
            .join(Asset, _member_assets(access))
            .where(EventAsset.tenant_id == access.tenant_id)
        )
        return int(
            await db.scalar(
                select(func.count())
                .select_from(Event)
                .where(
                    Event.tenant_id == access.tenant_id,
                    Event.status == EventStatus.SUGGESTED,
                    Event.id.in_(visible),
                )
            )
            or 0
        )

    async def _suggestion(self, db: AsyncSession, access: OrgAccess, event_id: UUID) -> Event:
        """Return an open suggestion; editors and admins only."""
        access.require(Role.EDITOR)
        event = await self.get(db, access, event_id)
        if event.status != EventStatus.SUGGESTED:
            raise ConflictError("This event is not a suggestion", code="event_not_suggested")
        return event

    async def _confirmed(self, db: AsyncSession, access: OrgAccess, event_id: UUID) -> Event:
        """Return a confirmed event; editors and admins only."""
        access.require(Role.EDITOR)
        event = await self.get(db, access, event_id)
        if event.status != EventStatus.CONFIRMED:
            raise ConflictError("Confirm the suggestion first", code="event_not_confirmed")
        return event

    @staticmethod
    async def _update_dates(db: AsyncSession, event: Event) -> None:
        """Set the dates of an event to the first and last capture time of its assets."""
        row = (
            await db.execute(
                select(func.min(Asset.captured_at), func.max(Asset.captured_at))
                .join(
                    EventAsset,
                    (EventAsset.tenant_id == Asset.tenant_id) & (EventAsset.asset_id == Asset.id),
                )
                .where(EventAsset.tenant_id == event.tenant_id, EventAsset.event_id == event.id)
            )
        ).one()
        starts_at: datetime | None = row[0]
        ends_at: datetime | None = row[1]
        event.starts_at, event.ends_at = starts_at, ends_at
        await db.flush()

    @staticmethod
    def _shown(access: OrgAccess, summary: EventSummary) -> bool:
        """Hide events whose assets the member cannot see, unless the member made the event."""
        return (
            access.role == Role.ADMIN
            or summary.asset_count > 0
            or summary.event.created_by == access.user_id
        )

    @staticmethod
    async def _summaries(
        db: AsyncSession, access: OrgAccess, events: Sequence[Event]
    ) -> list[EventSummary]:
        """Count the visible assets of events and pick the newest one as cover."""
        if not events:
            return []
        ids = [event.id for event in events]
        where = (EventAsset.tenant_id == access.tenant_id, EventAsset.event_id.in_(ids))
        counted = await db.execute(
            select(EventAsset.event_id, func.count())
            .join(Asset, _member_assets(access))
            .where(*where)
            .group_by(EventAsset.event_id)
        )
        counts: dict[UUID, int] = dict(counted.all())
        newest = await db.execute(
            select(EventAsset.event_id, Asset)
            .join(Asset, _member_assets(access))
            .where(*where)
            .order_by(EventAsset.event_id, Asset.id.desc())
            .ext(distinct_on(EventAsset.event_id))
        )
        covers: dict[UUID, Asset] = dict(newest.all())
        return [
            EventSummary(event, counts.get(event.id, 0), covers.get(event.id)) for event in events
        ]

    async def _record(
        self,
        db: AsyncSession,
        access: OrgAccess,
        action: str,
        event_id: UUID,
        details: dict[str, str] | None = None,
    ) -> None:
        """Audit an event change."""
        await self._audit.record(
            db,
            AuditEntry(
                action,
                AuditResult.SUCCESS,
                tenant_id=access.tenant_id,
                actor_user_id=access.user_id,
                target_type="event",
                target_id=str(event_id),
                details=details or {},
            ),
        )
