from collections import defaultdict
from collections.abc import Collection as Ids
from collections.abc import Sequence
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from framevory.assets.access import asset_visible, collection_visible
from framevory.assets.models import Asset, AssetStatus
from framevory.assets.service import AssetService
from framevory.audit.models import AuditResult
from framevory.audit.service import AuditEntry, AuditLog
from framevory.collections.models import (
    Collection,
    CollectionAsset,
    CollectionColor,
    CollectionGrant,
)
from framevory.common.errors import (
    ConflictError,
    InvalidInputError,
    NotFoundError,
    PermissionDeniedError,
)
from framevory.orgs.access import OrgAccess
from framevory.orgs.models import Group, Role

HIDDEN_STATUSES = (AssetStatus.DELETED, AssetStatus.MISSING)
COVERS = 3


@dataclass(frozen=True)
class CollectionSummary:
    """A collection with what the member may see of it."""

    collection: Collection
    asset_count: int
    covers: list[Asset]


class CollectionService:
    """Named sets of assets; restricted collections hide their assets from other groups."""

    def __init__(self, assets: AssetService, audit: AuditLog) -> None:
        self._assets = assets
        self._audit = audit

    async def list_collections(
        self, db: AsyncSession, access: OrgAccess
    ) -> list[CollectionSummary]:
        """Return the collections the member may see with visible asset counts and covers."""
        collections = (
            await db.scalars(
                select(Collection)
                .where(Collection.tenant_id == access.tenant_id, collection_visible(access))
                .order_by(Collection.name)
            )
        ).all()
        return await self._summaries(db, access, collections)

    async def summary(
        self, db: AsyncSession, access: OrgAccess, collection_id: UUID
    ) -> CollectionSummary:
        """Return one visible collection with its count and cover."""
        collection = await self.get(db, access, collection_id)
        return (await self._summaries(db, access, [collection]))[0]

    async def get(self, db: AsyncSession, access: OrgAccess, collection_id: UUID) -> Collection:
        """Return a collection the member may see or raise not found."""
        collection = await db.scalar(
            select(Collection).where(
                Collection.tenant_id == access.tenant_id,
                Collection.id == collection_id,
                collection_visible(access),
            )
        )
        if collection is None:
            raise NotFoundError("Collection not found")
        return collection

    async def create(
        self,
        db: AsyncSession,
        access: OrgAccess,
        name: str,
        description: str,
        color: CollectionColor | None = None,
    ) -> Collection:
        """Create an open collection; without a color it gets the least used one."""
        access.require(Role.EDITOR)
        await self._ensure_name_free(db, access, name)
        collection = Collection(
            tenant_id=access.tenant_id,
            name=name.strip(),
            description=description.strip(),
            color=color or await self._least_used_color(db, access),
            created_by=access.user_id,
        )
        db.add(collection)
        await db.flush()
        await self._record(db, access, "collection.create", collection.id)
        return collection

    async def update(
        self,
        db: AsyncSession,
        access: OrgAccess,
        collection_id: UUID,
        *,
        name: str | None,
        description: str | None,
        color: CollectionColor | None = None,
    ) -> Collection:
        """Change the name, text or color of a collection; its creator and admins only."""
        collection = await self._managed(db, access, collection_id)
        if name is not None and name.strip() != collection.name:
            await self._ensure_name_free(db, access, name)
            collection.name = name.strip()
        if description is not None:
            collection.description = description.strip()
        if color is not None:
            collection.color = color
        await db.flush()
        await self._record(db, access, "collection.update", collection.id)
        return collection

    async def delete(self, db: AsyncSession, access: OrgAccess, collection_id: UUID) -> None:
        """Delete a collection; its assets stay in the library."""
        collection = await self._managed(db, access, collection_id)
        await db.delete(collection)
        await self._record(db, access, "collection.delete", collection_id)

    async def set_access(
        self,
        db: AsyncSession,
        access: OrgAccess,
        collection_id: UUID,
        *,
        restricted: bool,
        group_ids: Ids[UUID],
    ) -> Collection:
        """Restrict a collection to some groups or open it again; admins only."""
        access.require(Role.ADMIN)
        collection = await self.get(db, access, collection_id)
        groups = set(group_ids)
        if groups:
            found = set(
                await db.scalars(
                    select(Group.id).where(
                        Group.tenant_id == access.tenant_id, Group.id.in_(list(groups))
                    )
                )
            )
            if found != groups:
                raise InvalidInputError("Unknown group", code="unknown_group")
        if not restricted and groups:
            raise InvalidInputError(
                "Only a restricted collection has groups", code="groups_need_restriction"
            )
        collection.restricted = restricted
        await db.execute(
            delete(CollectionGrant).where(
                CollectionGrant.tenant_id == access.tenant_id,
                CollectionGrant.collection_id == collection.id,
            )
        )
        for group_id in sorted(groups):
            db.add(
                CollectionGrant(
                    tenant_id=access.tenant_id, collection_id=collection.id, group_id=group_id
                )
            )
        await db.flush()
        await self._record(
            db,
            access,
            "collection.access",
            collection.id,
            {"restricted": str(restricted), "groups": str(len(groups))},
        )
        return collection

    async def group_ids(
        self, db: AsyncSession, access: OrgAccess, collection_id: UUID
    ) -> list[UUID]:
        """Return the groups that may see a restricted collection."""
        await self.get(db, access, collection_id)
        return list(
            await db.scalars(
                select(CollectionGrant.group_id)
                .where(
                    CollectionGrant.tenant_id == access.tenant_id,
                    CollectionGrant.collection_id == collection_id,
                )
                .order_by(CollectionGrant.group_id)
            )
        )

    async def list_assets(
        self,
        db: AsyncSession,
        access: OrgAccess,
        collection_id: UUID,
        *,
        limit: int,
        before: UUID | None = None,
    ) -> Sequence[Asset]:
        """Return the visible assets of a collection, newest first."""
        await self.get(db, access, collection_id)
        statement = (
            select(Asset)
            .join(
                CollectionAsset,
                (CollectionAsset.tenant_id == Asset.tenant_id)
                & (CollectionAsset.asset_id == Asset.id),
            )
            .where(
                CollectionAsset.tenant_id == access.tenant_id,
                CollectionAsset.collection_id == collection_id,
                asset_visible(access),
                Asset.status.not_in(HIDDEN_STATUSES),
            )
            .order_by(Asset.id.desc())
            .limit(limit)
        )
        if before is not None:
            statement = statement.where(Asset.id < before)
        return (await db.scalars(statement)).all()

    async def add_assets(
        self, db: AsyncSession, access: OrgAccess, collection_id: UUID, asset_ids: Ids[UUID]
    ) -> None:
        """Put visible assets in a visible collection; editors and admins only."""
        access.require(Role.EDITOR)
        await self.get(db, access, collection_id)
        assets = await self._assets.get_many(db, access, asset_ids)
        added = await db.scalars(
            insert(CollectionAsset)
            .values(
                [
                    {
                        "tenant_id": access.tenant_id,
                        "collection_id": collection_id,
                        "asset_id": asset.id,
                        "added_by": access.user_id,
                    }
                    for asset in assets
                ]
            )
            .on_conflict_do_nothing()
            .returning(CollectionAsset.asset_id)
        )
        for asset_id in added.all():
            await self._record(
                db, access, "collection.asset_add", collection_id, {"asset_id": str(asset_id)}
            )

    async def remove_assets(
        self, db: AsyncSession, access: OrgAccess, collection_id: UUID, asset_ids: Ids[UUID]
    ) -> None:
        """Take visible assets out of a collection; editors and admins only."""
        access.require(Role.EDITOR)
        await self.get(db, access, collection_id)
        assets = await self._assets.get_many(db, access, asset_ids)
        removed = await db.scalars(
            delete(CollectionAsset)
            .where(
                CollectionAsset.tenant_id == access.tenant_id,
                CollectionAsset.collection_id == collection_id,
                CollectionAsset.asset_id.in_([asset.id for asset in assets]),
            )
            .returning(CollectionAsset.asset_id)
        )
        gone = removed.all()
        if not gone:
            raise NotFoundError("The assets are not in this collection")
        for asset_id in gone:
            await self._record(
                db, access, "collection.asset_remove", collection_id, {"asset_id": str(asset_id)}
            )

    @staticmethod
    async def of_assets(
        db: AsyncSession, access: OrgAccess, asset_ids: Ids[UUID]
    ) -> dict[UUID, list[Collection]]:
        """Return the visible collections that contain each asset, by name."""
        found: dict[UUID, list[Collection]] = defaultdict(list)
        if not asset_ids:
            return found
        rows = await db.execute(
            select(CollectionAsset.asset_id, Collection)
            .join(
                Collection,
                (Collection.tenant_id == CollectionAsset.tenant_id)
                & (Collection.id == CollectionAsset.collection_id),
            )
            .where(
                CollectionAsset.tenant_id == access.tenant_id,
                CollectionAsset.asset_id.in_(asset_ids),
                collection_visible(access),
            )
            .order_by(Collection.name)
        )
        for asset_id, collection in rows:
            found[asset_id].append(collection)
        return found

    @staticmethod
    async def _least_used_color(db: AsyncSession, access: OrgAccess) -> CollectionColor:
        """Return the first color that the fewest collections of the organization use."""
        rows = await db.execute(
            select(Collection.color, func.count())
            .where(Collection.tenant_id == access.tenant_id)
            .group_by(Collection.color)
        )
        used: dict[str, int] = dict(rows.all())
        return min(CollectionColor, key=lambda color: used.get(color, 0))

    async def _summaries(
        self, db: AsyncSession, access: OrgAccess, collections: Sequence[Collection]
    ) -> list[CollectionSummary]:
        """Count the visible assets of collections and pick the newest ones as covers."""
        if not collections:
            return []
        ids = [collection.id for collection in collections]
        joined = (Asset.tenant_id == CollectionAsset.tenant_id) & (
            Asset.id == CollectionAsset.asset_id
        )
        where = (
            CollectionAsset.tenant_id == access.tenant_id,
            CollectionAsset.collection_id.in_(ids),
            asset_visible(access),
            Asset.status.not_in(HIDDEN_STATUSES),
        )
        counted = await db.execute(
            select(CollectionAsset.collection_id, func.count())
            .join(Asset, joined)
            .where(*where)
            .group_by(CollectionAsset.collection_id)
        )
        counts: dict[UUID, int] = dict(counted.all())
        place = func.row_number().over(
            partition_by=CollectionAsset.collection_id, order_by=Asset.id.desc()
        )
        ranked = (
            select(CollectionAsset.collection_id, Asset.id.label("asset_id"), place.label("place"))
            .join(Asset, joined)
            .where(*where)
            .subquery()
        )
        newest = await db.execute(
            select(ranked.c.collection_id, Asset)
            .join(Asset, Asset.id == ranked.c.asset_id)
            .where(ranked.c.place <= COVERS)
            .order_by(ranked.c.place)
        )
        covers: dict[UUID, list[Asset]] = defaultdict(list)
        for collection_id, asset in newest:
            covers[collection_id].append(asset)
        return [
            CollectionSummary(collection, counts.get(collection.id, 0), covers[collection.id])
            for collection in collections
        ]

    async def _managed(
        self, db: AsyncSession, access: OrgAccess, collection_id: UUID
    ) -> Collection:
        """Return a collection that the member may rename or delete."""
        access.require(Role.EDITOR)
        collection = await self.get(db, access, collection_id)
        if access.role != Role.ADMIN and collection.created_by != access.user_id:
            raise PermissionDeniedError("Only its creator or an admin can change this collection")
        return collection

    async def _ensure_name_free(self, db: AsyncSession, access: OrgAccess, name: str) -> None:
        """Refuse a collection name that is already used in the organization."""
        taken = await db.scalar(
            select(Collection.id).where(
                Collection.tenant_id == access.tenant_id, Collection.name == name.strip()
            )
        )
        if taken is not None:
            raise ConflictError(
                "A collection with this name already exists", code="collection_name_taken"
            )

    async def _record(
        self,
        db: AsyncSession,
        access: OrgAccess,
        action: str,
        collection_id: UUID,
        details: dict[str, str] | None = None,
    ) -> None:
        """Audit a collection change."""
        await self._audit.record(
            db,
            AuditEntry(
                action,
                AuditResult.SUCCESS,
                tenant_id=access.tenant_id,
                actor_user_id=access.user_id,
                target_type="collection",
                target_id=str(collection_id),
                details=details or {},
            ),
        )
