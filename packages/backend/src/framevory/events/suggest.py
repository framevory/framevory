import hashlib
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import PurePosixPath
from uuid import UUID

from sqlalchemy import delete, exists, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from framevory.assets.models import Asset, AssetStatus
from framevory.config.schema import EventsConfig
from framevory.db.context import set_request_context, set_worker_context
from framevory.events.models import Event, EventAsset, EventOrigin, EventStatus
from framevory.jobs.models import Job
from framevory.jobs.service import JobRequest
from framevory.orgs.models import Organization
from framevory.sources.models import Source, SourceKind

SUGGEST_KIND = "events.suggest"
HIDDEN_STATUSES = (AssetStatus.DELETED, AssetStatus.MISSING)


@dataclass(frozen=True)
class Candidate:
    """An asset with a capture time that no person has grouped yet."""

    asset_id: UUID
    source_id: UUID
    folder: str | None
    captured_at: datetime


@dataclass(frozen=True)
class Suggestion:
    """A group of assets that look like one occasion."""

    name: str
    starts_at: datetime
    ends_at: datetime
    asset_ids: tuple[UUID, ...]

    @property
    def fingerprint(self) -> bytes:
        """Identify the group by its members, so an unchanged group keeps its suggestion."""
        return hashlib.sha256(b"".join(sorted(item.bytes for item in self.asset_ids))).digest()


def suggest_job(tenant_id: UUID) -> JobRequest:
    """Ask for new event suggestions in one organization."""
    return JobRequest(
        kind=SUGGEST_KIND,
        queue="maintenance",
        idempotency_key=f"{SUGGEST_KIND}:{tenant_id}",
        tenant_id=tenant_id,
        max_attempts=3,
    )


def folder_of(external_id: str, kind: str) -> str | None:
    """Return the folder of a file in an external source; uploads have no folder."""
    if kind == SourceKind.MANAGED:
        return None
    parent = str(PurePosixPath(external_id).parent)
    return None if parent in ("", ".") else parent


def _name(group: Sequence[Candidate]) -> str:
    """Name a group after its folder, else after its dates."""
    folder = group[0].folder
    if folder:
        return PurePosixPath(folder).name[:200]
    first, last = group[0].captured_at.date(), group[-1].captured_at.date()
    return first.isoformat() if first == last else f"{first.isoformat()} to {last.isoformat()}"


def group_candidates(
    candidates: Sequence[Candidate], gap: timedelta, min_assets: int
) -> list[Suggestion]:
    """Split assets of one source and folder where the time between two captures exceeds a gap."""
    ordered = sorted(
        candidates, key=lambda item: (str(item.source_id), item.folder or "", item.captured_at)
    )
    groups: list[list[Candidate]] = []
    for candidate in ordered:
        previous = groups[-1][-1] if groups else None
        if (
            previous is None
            or previous.source_id != candidate.source_id
            or previous.folder != candidate.folder
            or candidate.captured_at - previous.captured_at > gap
        ):
            groups.append([])
        groups[-1].append(candidate)
    return [
        Suggestion(
            _name(group),
            group[0].captured_at,
            group[-1].captured_at,
            tuple(item.asset_id for item in group),
        )
        for group in groups
        if len(group) >= min_assets
    ]


class EventSuggester:
    """Replace the open suggestions of organizations with groups of their ungrouped assets."""

    def __init__(
        self, session_factory: async_sessionmaker[AsyncSession], config: EventsConfig
    ) -> None:
        self._session_factory = session_factory
        self._gap = timedelta(hours=config.gap_hours)
        self._min_assets = config.min_assets

    async def __call__(self, job: Job) -> None:
        """Suggest events for the job's organization, or for every organization."""
        tenants = [job.tenant_id] if job.tenant_id else await self._tenants()
        for tenant_id in tenants:
            await self.suggest(tenant_id)

    async def suggest(self, tenant_id: UUID) -> int:
        """Rebuild the suggestions of one organization; return how many are open."""
        async with self._session_factory() as db, db.begin():
            await set_worker_context(db, tenant_id)
            suggestions = group_candidates(
                await self._candidates(db, tenant_id), self._gap, self._min_assets
            )
            wanted = {suggestion.fingerprint: suggestion for suggestion in suggestions}
            current = (
                await db.scalars(
                    select(Event).where(
                        Event.tenant_id == tenant_id, Event.status == EventStatus.SUGGESTED
                    )
                )
            ).all()
            kept = {event.fingerprint for event in current if event.fingerprint in wanted}
            stale = [event.id for event in current if event.fingerprint not in wanted]
            if stale:
                await db.execute(delete(Event).where(Event.id.in_(stale)))
            for fingerprint, suggestion in wanted.items():
                if fingerprint not in kept:
                    await self._add(db, tenant_id, suggestion)
            return len(wanted)

    @staticmethod
    async def _candidates(db: AsyncSession, tenant_id: UUID) -> list[Candidate]:
        """Return dated assets that are in no confirmed or dismissed event."""
        decided = exists().where(
            EventAsset.tenant_id == Asset.tenant_id,
            EventAsset.asset_id == Asset.id,
            Event.tenant_id == EventAsset.tenant_id,
            Event.id == EventAsset.event_id,
            Event.status != EventStatus.SUGGESTED,
        )
        rows = await db.execute(
            select(Asset.id, Asset.source_id, Asset.external_id, Asset.captured_at, Source.kind)
            .join(Source, (Source.tenant_id == Asset.tenant_id) & (Source.id == Asset.source_id))
            .where(
                Asset.tenant_id == tenant_id,
                Asset.captured_at.is_not(None),
                Asset.status.not_in(HIDDEN_STATUSES),
                ~decided,
            )
        )
        return [
            Candidate(asset_id, source_id, folder_of(external_id, kind), captured_at)
            for asset_id, source_id, external_id, captured_at, kind in rows
            if captured_at is not None
        ]

    @staticmethod
    async def _add(db: AsyncSession, tenant_id: UUID, suggestion: Suggestion) -> None:
        """Store one suggestion with its assets."""
        event = Event(
            tenant_id=tenant_id,
            name=suggestion.name,
            status=EventStatus.SUGGESTED,
            origin=EventOrigin.SUGGESTED,
            fingerprint=suggestion.fingerprint,
            starts_at=suggestion.starts_at,
            ends_at=suggestion.ends_at,
        )
        db.add(event)
        await db.flush()
        db.add_all(
            EventAsset(tenant_id=tenant_id, event_id=event.id, asset_id=asset_id)
            for asset_id in suggestion.asset_ids
        )
        await db.flush()

    async def _tenants(self) -> list[UUID]:
        """Return the id of every organization."""
        async with self._session_factory() as db, db.begin():
            await set_request_context(db, instance_admin=True)
            return list(await db.scalars(select(Organization.id).order_by(Organization.id)))
