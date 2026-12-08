from collections.abc import Sequence
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from framevory.assets.models import Asset, AssetStatus
from framevory.audit.models import AuditResult
from framevory.audit.service import AuditEntry, AuditLog
from framevory.common.clock import utcnow
from framevory.common.errors import ConflictError, NotFoundError, PermissionDeniedError
from framevory.orgs.access import OrgAccess
from framevory.orgs.models import Role
from framevory.sources.access import visible_source_ids
from framevory.sources.models import Source, SourceKind


class AssetService:
    """The asset registry: what each organization's sources contain."""

    def __init__(self, audit: AuditLog) -> None:
        self._audit = audit

    async def list_assets(
        self,
        db: AsyncSession,
        access: OrgAccess,
        *,
        limit: int,
        before: UUID | None = None,
        source_id: UUID | None = None,
        status: AssetStatus | None = None,
    ) -> Sequence[Asset]:
        """Return visible assets, newest first before a cursor; deleted assets are hidden."""
        statement = (
            select(Asset)
            .where(
                Asset.tenant_id == access.tenant_id,
                Asset.source_id.in_(visible_source_ids(access)),
                Asset.status != AssetStatus.DELETED,
            )
            .order_by(Asset.id.desc())
            .limit(limit)
        )
        if before is not None:
            statement = statement.where(Asset.id < before)
        if source_id is not None:
            statement = statement.where(Asset.source_id == source_id)
        if status is not None:
            statement = statement.where(Asset.status == status)
        return (await db.scalars(statement)).all()

    async def get(self, db: AsyncSession, access: OrgAccess, asset_id: UUID) -> Asset:
        """Return a visible asset or raise not found."""
        asset = await db.scalar(
            select(Asset).where(
                Asset.id == asset_id,
                Asset.tenant_id == access.tenant_id,
                Asset.source_id.in_(visible_source_ids(access)),
                Asset.status != AssetStatus.DELETED,
            )
        )
        if asset is None:
            raise NotFoundError("Asset not found")
        return asset

    async def get_with_source(
        self, db: AsyncSession, access: OrgAccess, asset_id: UUID
    ) -> tuple[Asset, Source]:
        """Return a visible asset and its source."""
        asset = await self.get(db, access, asset_id)
        source = await db.scalar(
            select(Source).where(Source.tenant_id == access.tenant_id, Source.id == asset.source_id)
        )
        if source is None:
            raise NotFoundError("Asset not found")
        return asset, source

    async def delete(self, db: AsyncSession, access: OrgAccess, asset_id: UUID) -> None:
        """Move an uploaded asset to the trash; files of external sources are never deleted."""
        access.require(Role.EDITOR)
        asset, source = await self.get_with_source(db, access, asset_id)
        if source.kind != SourceKind.MANAGED:
            raise ConflictError("Files of external sources are read-only", code="read_only_source")
        if access.role != Role.ADMIN and asset.created_by != access.user_id:
            raise PermissionDeniedError("Editors can delete only their own uploads")
        asset.status = AssetStatus.DELETED
        asset.deleted_at = utcnow()
        await self._audit.record(
            db,
            AuditEntry(
                "asset.delete",
                AuditResult.SUCCESS,
                tenant_id=access.tenant_id,
                actor_user_id=access.user_id,
                target_type="asset",
                target_id=str(asset.id),
            ),
        )
