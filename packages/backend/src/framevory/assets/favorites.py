from collections.abc import Collection, Sequence
from uuid import UUID

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from framevory.assets.access import asset_visible
from framevory.assets.models import Asset, AssetStatus, Favorite
from framevory.assets.service import AssetService
from framevory.orgs.access import OrgAccess

HIDDEN_STATUSES = (AssetStatus.DELETED, AssetStatus.MISSING)


class FavoriteService:
    """Assets that a member marked; each member sees only their own favorites."""

    def __init__(self, assets: AssetService) -> None:
        self._assets = assets

    @staticmethod
    async def list_assets(
        db: AsyncSession, access: OrgAccess, *, limit: int, before: UUID | None = None
    ) -> Sequence[Asset]:
        """Return the member's visible favorite assets, newest asset first."""
        statement = (
            select(Asset)
            .join(
                Favorite, (Favorite.tenant_id == Asset.tenant_id) & (Favorite.asset_id == Asset.id)
            )
            .where(
                Favorite.tenant_id == access.tenant_id,
                Favorite.user_id == access.user_id,
                asset_visible(access),
                Asset.status.not_in(HIDDEN_STATUSES),
            )
            .order_by(Asset.id.desc())
            .limit(limit)
        )
        if before is not None:
            statement = statement.where(Asset.id < before)
        return (await db.scalars(statement)).all()

    async def add(self, db: AsyncSession, access: OrgAccess, asset_ids: Collection[UUID]) -> None:
        """Mark visible assets as favorites."""
        assets = await self._assets.get_many(db, access, asset_ids)
        marks = [
            {"tenant_id": access.tenant_id, "user_id": access.user_id, "asset_id": asset.id}
            for asset in assets
        ]
        await db.execute(insert(Favorite).values(marks).on_conflict_do_nothing())

    @staticmethod
    async def remove(db: AsyncSession, access: OrgAccess, asset_ids: Collection[UUID]) -> None:
        """Remove favorite marks; removing a missing mark changes nothing."""
        await db.execute(
            delete(Favorite).where(
                Favorite.tenant_id == access.tenant_id,
                Favorite.user_id == access.user_id,
                Favorite.asset_id.in_(asset_ids),
            )
        )

    @staticmethod
    async def marked(db: AsyncSession, access: OrgAccess, asset_ids: Collection[UUID]) -> set[UUID]:
        """Return which of these assets the member marked."""
        if not asset_ids:
            return set()
        rows = await db.scalars(
            select(Favorite.asset_id).where(
                Favorite.tenant_id == access.tenant_id,
                Favorite.user_id == access.user_id,
                Favorite.asset_id.in_(list(asset_ids)),
            )
        )
        return set(rows)
