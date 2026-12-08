from collections.abc import Sequence
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import delete, func, or_, select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from framevory.assets.models import Asset, AssetStatus
from framevory.audit.models import AuditResult
from framevory.audit.service import AuditEntry, AuditLog
from framevory.common.errors import NotFoundError
from framevory.media.models import DuplicateCandidate, DuplicateKind, DuplicateStatus
from framevory.orgs.access import OrgAccess
from framevory.orgs.models import Role
from framevory.sources.access import visible_source_ids

MAX_MATCHES = 50
HASH_BITS = 64
MIN_HASH_BITS = 8  # flat pictures hash to almost all zeros or ones and all look alike
HIDDEN_STATUSES = (AssetStatus.DELETED, AssetStatus.MISSING)
_SIMILAR = text(
    "SELECT id, bit_count((phash # :phash)::bit(64)) AS distance FROM assets"
    " WHERE tenant_id = :tenant_id AND id <> :asset_id AND status = 'ready'"
    " AND phash IS NOT NULL AND bit_count((phash # :phash)::bit(64)) <= :distance"
    " AND bit_count(phash::bit(64)) BETWEEN :min_bits AND :max_bits"
    " ORDER BY distance LIMIT :max_rows"
)


def has_detail(phash: int) -> bool:
    """Return whether a perceptual hash carries enough detail to compare pictures."""
    bits = (phash & ((1 << HASH_BITS) - 1)).bit_count()
    return MIN_HASH_BITS <= bits <= HASH_BITS - MIN_HASH_BITS


@dataclass(frozen=True)
class DuplicatePair:
    """A candidate with both of its assets."""

    candidate: DuplicateCandidate
    first: Asset
    second: Asset


class DuplicateFinder:
    """Find assets of the same organization that are byte-identical or look the same."""

    def __init__(self, max_distance: int) -> None:
        self._max_distance = max_distance

    async def refresh(self, db: AsyncSession, asset: Asset) -> int:
        """Replace the open candidates of an asset with its current matches; return their count."""
        await db.execute(
            delete(DuplicateCandidate).where(
                DuplicateCandidate.tenant_id == asset.tenant_id,
                DuplicateCandidate.status == DuplicateStatus.OPEN,
                or_(
                    DuplicateCandidate.first_id == asset.id,
                    DuplicateCandidate.second_id == asset.id,
                ),
            )
        )
        matches: dict[UUID, tuple[DuplicateKind, int]] = {}
        if asset.phash is not None and has_detail(asset.phash):
            rows = await db.execute(
                _SIMILAR,
                {
                    "phash": asset.phash,
                    "tenant_id": asset.tenant_id,
                    "asset_id": asset.id,
                    "distance": self._max_distance,
                    "min_bits": MIN_HASH_BITS,
                    "max_bits": HASH_BITS - MIN_HASH_BITS,
                    "max_rows": MAX_MATCHES,
                },
            )
            matches.update({other: (DuplicateKind.SIMILAR, distance) for other, distance in rows})
        if asset.sha256 is not None:
            identical = await db.scalars(
                select(Asset.id)
                .where(
                    Asset.tenant_id == asset.tenant_id,
                    Asset.id != asset.id,
                    Asset.sha256 == asset.sha256,
                    Asset.status.not_in(HIDDEN_STATUSES),
                )
                .limit(MAX_MATCHES)
            )
            matches.update(dict.fromkeys(identical, (DuplicateKind.EXACT, 0)))
        if not matches:
            return 0
        rows_to_add = [
            {
                "tenant_id": asset.tenant_id,
                "first_id": min(asset.id, other),
                "second_id": max(asset.id, other),
                "kind": kind,
                "distance": distance,
                "status": DuplicateStatus.OPEN,
            }
            for other, (kind, distance) in matches.items()
        ]
        await db.execute(insert(DuplicateCandidate).values(rows_to_add).on_conflict_do_nothing())
        return len(rows_to_add)


class DuplicateService:
    """Review of duplicate candidates; nothing is ever deleted automatically."""

    def __init__(self, audit: AuditLog) -> None:
        self._audit = audit

    async def list_open(
        self, db: AsyncSession, access: OrgAccess, *, limit: int, before: UUID | None = None
    ) -> Sequence[DuplicatePair]:
        """Return open candidates whose two assets the member may see, newest first."""
        first, second = aliased(Asset), aliased(Asset)
        visible = visible_source_ids(access)
        statement = (
            select(DuplicateCandidate, first, second)
            .join(
                first,
                (first.tenant_id == DuplicateCandidate.tenant_id)
                & (first.id == DuplicateCandidate.first_id),
            )
            .join(
                second,
                (second.tenant_id == DuplicateCandidate.tenant_id)
                & (second.id == DuplicateCandidate.second_id),
            )
            .where(
                DuplicateCandidate.tenant_id == access.tenant_id,
                DuplicateCandidate.status == DuplicateStatus.OPEN,
                first.source_id.in_(visible),
                second.source_id.in_(visible),
                first.status.not_in(HIDDEN_STATUSES),
                second.status.not_in(HIDDEN_STATUSES),
            )
            .order_by(DuplicateCandidate.id.desc())
            .limit(limit)
        )
        if before is not None:
            statement = statement.where(DuplicateCandidate.id < before)
        rows = await db.execute(statement)
        return [DuplicatePair(candidate, one, two) for candidate, one, two in rows]

    async def dismiss(self, db: AsyncSession, access: OrgAccess, candidate_id: UUID) -> None:
        """Mark a candidate as not a duplicate; editors and admins only."""
        access.require(Role.EDITOR)
        candidate = await db.scalar(
            select(DuplicateCandidate).where(
                DuplicateCandidate.tenant_id == access.tenant_id,
                DuplicateCandidate.id == candidate_id,
                DuplicateCandidate.status == DuplicateStatus.OPEN,
            )
        )
        if candidate is None or not await self._visible(db, access, candidate):
            raise NotFoundError("Duplicate candidate not found")
        candidate.status = DuplicateStatus.DISMISSED
        candidate.reviewed_by = access.user_id
        await self._audit.record(
            db,
            AuditEntry(
                "duplicate.dismiss",
                AuditResult.SUCCESS,
                tenant_id=access.tenant_id,
                actor_user_id=access.user_id,
                target_type="duplicate_candidate",
                target_id=str(candidate.id),
            ),
        )

    async def _visible(
        self, db: AsyncSession, access: OrgAccess, candidate: DuplicateCandidate
    ) -> bool:
        """Tell whether the member may see both assets of a candidate."""
        count = await db.scalar(
            select(func.count())
            .select_from(Asset)
            .where(
                Asset.tenant_id == access.tenant_id,
                Asset.id.in_((candidate.first_id, candidate.second_id)),
                Asset.source_id.in_(visible_source_ids(access)),
                Asset.status.not_in(HIDDEN_STATUSES),
            )
        )
        return count == 2
