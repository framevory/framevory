from collections.abc import Sequence
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from framevory.assets.models import Asset, AssetStatus
from framevory.assets.service import AssetService
from framevory.audit.models import AuditResult
from framevory.audit.service import AuditEntry, AuditLog
from framevory.common.clock import utcnow
from framevory.common.errors import ConflictError, NotFoundError
from framevory.jobs.models import Job
from framevory.jobs.service import JobQueue
from framevory.media.jobs import INDEX_KIND, embed_job, index_job, version_digest
from framevory.media.models import (
    Derivative,
    DerivativeKind,
    Description,
    SegmentKind,
    Video,
    VideoSegment,
)
from framevory.orgs.access import OrgAccess
from framevory.orgs.models import Role


class MediaService:
    """Derivatives, descriptions and reindexing of the assets a member may see."""

    def __init__(
        self, assets: AssetService, jobs: JobQueue, audit: AuditLog, profiles: Sequence[str] = ()
    ) -> None:
        self._assets = assets
        self._jobs = jobs
        self._audit = audit
        self._profiles = tuple(profiles)

    @staticmethod
    async def current_derivatives(
        db: AsyncSession, tenant_id: UUID, assets: Sequence[Asset]
    ) -> dict[tuple[UUID, str], str]:
        """Return the version of each derivative that matches its asset's current version."""
        if not assets:
            return {}
        digests = {asset.id: version_digest(asset.version) for asset in assets}
        rows = await db.execute(
            select(Derivative.asset_id, Derivative.kind, Derivative.version).where(
                Derivative.tenant_id == tenant_id, Derivative.asset_id.in_(list(digests))
            )
        )
        return {
            (asset_id, kind): version
            for asset_id, kind, version in rows
            if digests.get(asset_id) == version
        }

    async def derivative(
        self, db: AsyncSession, access: OrgAccess, asset_id: UUID, kind: DerivativeKind
    ) -> Derivative:
        """Return a visible asset's current derivative or raise not found."""
        asset = await self._assets.get(db, access, asset_id)
        derivative = await db.get(Derivative, (access.tenant_id, asset.id, kind))
        if derivative is None or derivative.version != version_digest(asset.version):
            raise NotFoundError("The image is not ready yet", code="derivative_not_ready")
        return derivative

    @staticmethod
    async def description(db: AsyncSession, asset: Asset) -> Description | None:
        """Return the description of the asset's current version, if any."""
        description = await db.get(Description, (asset.tenant_id, asset.id))
        if description is None or description.version != version_digest(asset.version):
            return None
        return description

    @staticmethod
    async def video(db: AsyncSession, asset: Asset) -> Video | None:
        """Return the stream metadata of the asset's current version, if it is a video."""
        video = await db.get(Video, (asset.tenant_id, asset.id))
        if video is None or video.version != version_digest(asset.version):
            return None
        return video

    async def segments(
        self, db: AsyncSession, access: OrgAccess, asset_id: UUID, kind: SegmentKind | None
    ) -> Sequence[VideoSegment]:
        """Return the scenes and speech of a visible video in time order."""
        asset = await self._assets.get(db, access, asset_id)
        statement = select(VideoSegment).where(
            VideoSegment.tenant_id == access.tenant_id,
            VideoSegment.asset_id == asset.id,
            VideoSegment.version == version_digest(asset.version),
        )
        if kind is not None:
            statement = statement.where(VideoSegment.kind == kind)
        return (
            await db.scalars(
                statement.order_by(VideoSegment.start_ms, VideoSegment.kind, VideoSegment.position)
            )
        ).all()

    async def keyframe(
        self, db: AsyncSession, access: OrgAccess, asset_id: UUID, segment_id: UUID
    ) -> VideoSegment:
        """Return a scene of a visible video that has a keyframe, or raise not found."""
        asset = await self._assets.get(db, access, asset_id)
        segment = await db.get(VideoSegment, (access.tenant_id, segment_id))
        if (
            segment is None
            or segment.asset_id != asset.id
            or segment.keyframe_key is None
            or segment.version != version_digest(asset.version)
        ):
            raise NotFoundError("The keyframe does not exist", code="keyframe_not_found")
        return segment

    async def reindex(self, db: AsyncSession, access: OrgAccess, asset_id: UUID) -> Asset:
        """Decode and describe an asset again; editors and admins only."""
        access.require(Role.EDITOR)
        access.require_active()
        asset = await self._assets.get(db, access, asset_id)
        if asset.status == AssetStatus.MISSING:
            raise ConflictError("The file is missing from its source", code="asset_missing")
        await self._jobs.enqueue(
            db, index_job(access.tenant_id, asset.id, asset.version, force=True)
        )
        asset.status = AssetStatus.PENDING
        asset.error_code = None
        await self._audit.record(
            db,
            AuditEntry(
                "asset.reindex",
                AuditResult.SUCCESS,
                tenant_id=access.tenant_id,
                actor_user_id=access.user_id,
                target_type="asset",
                target_id=str(asset.id),
            ),
        )
        await db.flush()
        await db.refresh(asset)
        return asset

    async def edit_caption(
        self, db: AsyncSession, access: OrgAccess, asset_id: UUID, revision: int, caption: str
    ) -> Asset:
        """Replace the human caption if nobody changed the asset since that revision; editors+."""
        access.require(Role.EDITOR)
        asset = await self._assets.get(db, access, asset_id)
        updated = await db.scalar(
            update(Asset)
            .where(
                Asset.tenant_id == access.tenant_id,
                Asset.id == asset.id,
                Asset.revision == revision,
            )
            .values(
                caption=caption.strip() or None,
                caption_by=access.user_id,
                caption_at=utcnow(),
                revision=Asset.revision + 1,
            )
            .returning(Asset.id)
        )
        if updated is None:
            raise ConflictError(
                "Someone changed this asset since you opened it", code="edit_conflict"
            )
        await db.refresh(asset)
        description = await self.description(db, asset)
        if description is not None:
            for profile in self._profiles:
                await self._jobs.enqueue(
                    db,
                    embed_job(
                        access.tenant_id, asset.id, description.version, profile, force=False
                    ),
                )
        await self._audit.record(
            db,
            AuditEntry(
                "asset.caption",
                AuditResult.SUCCESS,
                tenant_id=access.tenant_id,
                actor_user_id=access.user_id,
                target_type="asset",
                target_id=str(asset.id),
            ),
        )
        return asset

    @staticmethod
    async def job_cancelled(db: AsyncSession, job: Job) -> None:
        """Mark an asset whose indexing was cancelled, so that it does not stay pending."""
        if job.kind != INDEX_KIND or job.tenant_id is None:
            return
        await db.execute(
            update(Asset)
            .where(
                Asset.tenant_id == job.tenant_id,
                Asset.id == UUID(str(job.payload["asset_id"])),
                Asset.status == AssetStatus.PENDING,
            )
            .values(status=AssetStatus.FAILED, error_code="cancelled")
        )
