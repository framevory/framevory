from collections import defaultdict
from collections.abc import Collection, Sequence
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from sqlalchemy import ColumnElement, func, literal, select, tuple_
from sqlalchemy.ext.asyncio import AsyncSession

from framevory.assets.access import asset_visible
from framevory.assets.filters import (
    AssetSelection,
    AssetSort,
    asset_date,
    filter_conditions,
)
from framevory.assets.models import Asset, AssetStatus
from framevory.audit.models import AuditResult
from framevory.audit.service import AuditEntry, AuditLog
from framevory.common.clock import utcnow
from framevory.common.errors import (
    ConflictError,
    InvalidInputError,
    NotFoundError,
    PermissionDeniedError,
)
from framevory.orgs.access import OrgAccess
from framevory.orgs.models import Role
from framevory.sources.models import Source, SourceKind


@dataclass(frozen=True)
class _Order:
    """Columns that sort assets without ties, all in the same direction."""

    keys: tuple[ColumnElement[Any], ...]
    descending: bool

    @classmethod
    def of(cls, sort: AssetSort) -> "_Order":
        """Return the order that a person selected."""
        identity = Asset.id.expression
        return {
            AssetSort.NEWEST: cls((identity,), descending=True),
            AssetSort.OLDEST: cls((identity,), descending=False),
            AssetSort.DATE: cls((asset_date(), identity), descending=True),
            AssetSort.NAME: cls((func.lower(Asset.name), identity), descending=False),
        }[sort]

    def reversed(self) -> "_Order":
        """Return the opposite order."""
        return _Order(self.keys, not self.descending)

    def clauses(self) -> list[ColumnElement[Any]]:
        """Return the clauses for ORDER BY."""
        return [key.desc() if self.descending else key.asc() for key in self.keys]

    def after(self, position: Sequence[Any]) -> ColumnElement[bool]:
        """Return the condition for assets that follow a position."""
        keys = tuple_(*self.keys)
        values = tuple_(
            *(literal(value, key.type) for key, value in zip(self.keys, position, strict=True))
        )
        return keys < values if self.descending else keys > values


def _selected(access: OrgAccess, selection: AssetSelection) -> list[ColumnElement[bool]]:
    """Return the conditions for the visible assets of a selection.

    Files that are missing in their source show in the library, but not in albums.
    """
    hidden = {AssetStatus.DELETED, AssetStatus.MISSING}
    if not selection.filters.album:
        hidden.remove(AssetStatus.MISSING)
    result = [
        Asset.tenant_id == access.tenant_id,
        asset_visible(access),
        Asset.status.not_in(hidden),
        *filter_conditions(access, selection.filters),
    ]
    if selection.status is not None:
        result.append(Asset.status == selection.status)
    return result


class AssetService:
    """The asset registry: what each organization's sources contain."""

    def __init__(self, audit: AuditLog) -> None:
        self._audit = audit

    async def list_assets(
        self,
        db: AsyncSession,
        access: OrgAccess,
        selection: AssetSelection | None = None,
        *,
        limit: int,
        after: UUID | None = None,
    ) -> Sequence[Asset]:
        """Return visible assets in the order of the selection, after an asset if one is given."""
        selection = selection or AssetSelection()
        order = _Order.of(selection.sort)
        statement = select(Asset).where(*_selected(access, selection))
        if after is not None:
            statement = statement.where(order.after(await self._position(db, access, order, after)))
        return (await db.scalars(statement.order_by(*order.clauses()).limit(limit))).all()

    @staticmethod
    async def count(db: AsyncSession, access: OrgAccess, selection: AssetSelection) -> int:
        """Return how many visible assets a selection has."""
        statement = select(func.count()).select_from(Asset).where(*_selected(access, selection))
        return await db.scalar(statement) or 0

    async def neighbors(
        self, db: AsyncSession, access: OrgAccess, asset_id: UUID, selection: AssetSelection
    ) -> tuple[UUID | None, UUID | None]:
        """Return the assets before and after a visible asset in a selection."""
        await self.get(db, access, asset_id)
        order = _Order.of(selection.sort)
        position = await self._position(db, access, order, asset_id)
        found = [
            await db.scalar(
                select(Asset.id)
                .where(*_selected(access, selection), way.after(position))
                .order_by(*way.clauses())
                .limit(1)
            )
            for way in (order.reversed(), order)
        ]
        return found[0], found[1]

    @staticmethod
    async def _position(
        db: AsyncSession, access: OrgAccess, order: "_Order", asset_id: UUID
    ) -> Sequence[Any]:
        """Return the values that place an asset in an order."""
        row = (
            await db.execute(
                select(*order.keys).where(
                    Asset.tenant_id == access.tenant_id, Asset.id == asset_id, asset_visible(access)
                )
            )
        ).one_or_none()
        if row is None:
            raise InvalidInputError("The cursor is not a visible asset", code="invalid_cursor")
        return row

    async def get(self, db: AsyncSession, access: OrgAccess, asset_id: UUID) -> Asset:
        """Return a visible asset or raise not found."""
        asset = await db.scalar(
            select(Asset).where(
                Asset.id == asset_id,
                Asset.tenant_id == access.tenant_id,
                asset_visible(access),
                Asset.status != AssetStatus.DELETED,
            )
        )
        if asset is None:
            raise NotFoundError("Asset not found")
        return asset

    async def get_many(
        self, db: AsyncSession, access: OrgAccess, asset_ids: Collection[UUID]
    ) -> Sequence[Asset]:
        """Return visible assets by id, or raise not found when one of them is not visible."""
        wanted = set(asset_ids)
        assets = (
            await db.scalars(
                select(Asset)
                .where(
                    Asset.id.in_(wanted),
                    Asset.tenant_id == access.tenant_id,
                    asset_visible(access),
                    Asset.status != AssetStatus.DELETED,
                )
                .order_by(Asset.id)
            )
        ).all()
        if len(assets) != len(wanted):
            raise NotFoundError("Asset not found")
        return assets

    async def by_source(
        self, db: AsyncSession, access: OrgAccess, asset_ids: Collection[UUID]
    ) -> list[tuple[Source, list[Asset]]]:
        """Return visible assets in groups with the source that has their files."""
        groups: dict[UUID, list[Asset]] = defaultdict(list)
        for asset in await self.get_many(db, access, asset_ids):
            groups[asset.source_id].append(asset)
        sources = await db.scalars(
            select(Source).where(Source.tenant_id == access.tenant_id, Source.id.in_(groups))
        )
        return [(source, groups[source.id]) for source in sources]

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
