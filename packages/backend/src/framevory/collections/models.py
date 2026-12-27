from datetime import datetime
from enum import StrEnum
from uuid import UUID

from sqlalchemy import (
    CheckConstraint,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    String,
    UniqueConstraint,
    false,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from framevory.common.clock import utcnow
from framevory.common.ids import uuid7
from framevory.db.base import Base


class CollectionColor(StrEnum):
    """Color that marks a collection on every page, in the order of selection."""

    BLUE = "blue"
    CLAY = "clay"
    TEAL = "teal"
    VIOLET = "violet"
    PINK = "pink"
    SAND = "sand"


COLOR_CHECK = "color IN ({})".format(", ".join(f"'{color}'" for color in CollectionColor))


class Collection(Base):
    """A named set of assets; a restricted collection hides its assets from other groups."""

    __tablename__ = "collections"
    __table_args__ = (
        UniqueConstraint("tenant_id", "name"),
        UniqueConstraint("tenant_id", "id"),
        CheckConstraint(COLOR_CHECK, name="color"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid7)
    tenant_id: Mapped[UUID] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(String(200))
    description: Mapped[str] = mapped_column(String(2000), default="", server_default="")
    color: Mapped[str] = mapped_column(String(16))
    restricted: Mapped[bool] = mapped_column(default=False, server_default=false())
    created_by: Mapped[UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(default=utcnow, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        default=utcnow, server_default=func.now(), onupdate=utcnow
    )


class CollectionAsset(Base):
    """An asset placed in a collection."""

    __tablename__ = "collection_assets"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "collection_id"],
            ["collections.tenant_id", "collections.id"],
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "asset_id"], ["assets.tenant_id", "assets.id"], ondelete="CASCADE"
        ),
        Index("ix_collection_assets_tenant_id_asset_id", "tenant_id", "asset_id"),
    )

    tenant_id: Mapped[UUID]
    collection_id: Mapped[UUID] = mapped_column(primary_key=True)
    asset_id: Mapped[UUID] = mapped_column(primary_key=True)
    added_by: Mapped[UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    added_at: Mapped[datetime] = mapped_column(default=utcnow, server_default=func.now())


class CollectionGrant(Base):
    """A group that may see a restricted collection and its assets."""

    __tablename__ = "collection_grants"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "collection_id"],
            ["collections.tenant_id", "collections.id"],
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "group_id"], ["groups.tenant_id", "groups.id"], ondelete="CASCADE"
        ),
    )

    tenant_id: Mapped[UUID]
    collection_id: Mapped[UUID] = mapped_column(primary_key=True)
    group_id: Mapped[UUID] = mapped_column(primary_key=True, index=True)
