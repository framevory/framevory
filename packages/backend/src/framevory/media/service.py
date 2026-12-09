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
from framevory.jobs.service import JobQueue
from framevory.media.formats import VIDEO_MEDIA_TYPES
from framevory.media.jobs import embed_job, index_job, version_digest
from framevory.media.models import Derivative, DerivativeKind, Description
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

    async def reindex(self, db: AsyncSession, access: OrgAccess, asset_id: UUID) -> Asset:
        """Decode and describe an asset again; editors and admins only."""
        access.require(Role.EDITOR)
        asset = await self._assets.get(db, access, asset_id)
        if asset.status == AssetStatus.MISSING:
            raise ConflictError("The file is missing from its source", code="asset_missing")
        if asset.media_type in VIDEO_MEDIA_TYPES:
            raise ConflictError("Video indexing is not available yet", code="not_supported")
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
