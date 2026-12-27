from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from uuid import UUID

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    LargeBinary,
    Numeric,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from framevory.common.clock import utcnow
from framevory.common.ids import uuid7
from framevory.db.base import Base

STATUS_CHECK = "status IN ('pending', 'ready', 'failed', 'missing', 'deleted')"


class AssetStatus(StrEnum):
    """Lifecycle of an asset record."""

    PENDING = "pending"
    READY = "ready"
    FAILED = "failed"
    MISSING = "missing"
    DELETED = "deleted"


class Asset(Base):
    """One original file of a source; the original stays in the source."""

    __tablename__ = "assets"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "source_id"], ["sources.tenant_id", "sources.id"], ondelete="CASCADE"
        ),
        UniqueConstraint("tenant_id", "source_id", "external_id"),
        UniqueConstraint("tenant_id", "id"),
        CheckConstraint(STATUS_CHECK, name="status"),
        CheckConstraint("orientation BETWEEN 1 AND 8", name="orientation"),
        Index("ix_assets_tenant_id_status", "tenant_id", "status"),
        Index("ix_assets_tenant_id_sha256", "tenant_id", "sha256"),
        Index("ix_assets_tenant_id_name", "tenant_id", text("lower(name)"), "id"),
        Index(
            "ix_assets_tenant_id_date",
            "tenant_id",
            text("coalesce(captured_at, modified_at, created_at)"),
            "id",
        ),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid7)
    tenant_id: Mapped[UUID] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"))
    source_id: Mapped[UUID]
    external_id: Mapped[str] = mapped_column(String(4096))
    version: Mapped[str] = mapped_column(String(255))
    name: Mapped[str] = mapped_column(String(1024))
    media_type: Mapped[str | None] = mapped_column(String(127))
    size: Mapped[int] = mapped_column(BigInteger)
    sha256: Mapped[bytes | None] = mapped_column(LargeBinary(32))
    status: Mapped[str] = mapped_column(String(16), default=AssetStatus.PENDING)
    error_code: Mapped[str | None] = mapped_column(String(64))
    width: Mapped[int | None]
    height: Mapped[int | None]
    orientation: Mapped[int | None] = mapped_column(SmallInteger)
    captured_at: Mapped[datetime | None]
    latitude: Mapped[Decimal | None] = mapped_column(Numeric(9, 6))
    longitude: Mapped[Decimal | None] = mapped_column(Numeric(9, 6))
    phash: Mapped[int | None] = mapped_column(BigInteger)
    duration_ms: Mapped[int | None]
    indexed_at: Mapped[datetime | None]
    modified_at: Mapped[datetime | None]
    last_seen_at: Mapped[datetime] = mapped_column(server_default=func.now())
    created_by: Mapped[UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    deleted_at: Mapped[datetime | None]
    caption: Mapped[str | None] = mapped_column(Text)
    caption_by: Mapped[UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    caption_at: Mapped[datetime | None]
    revision: Mapped[int] = mapped_column(default=1, server_default="1")
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now(), onupdate=func.now())


class Favorite(Base):
    """An asset that one member marked to find again."""

    __tablename__ = "favorites"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "asset_id"], ["assets.tenant_id", "assets.id"], ondelete="CASCADE"
        ),
        ForeignKeyConstraint(
            ["tenant_id", "user_id"],
            ["memberships.tenant_id", "memberships.user_id"],
            ondelete="CASCADE",
        ),
    )

    tenant_id: Mapped[UUID] = mapped_column(primary_key=True)
    user_id: Mapped[UUID] = mapped_column(primary_key=True)
    asset_id: Mapped[UUID] = mapped_column(primary_key=True)
    created_at: Mapped[datetime] = mapped_column(default=utcnow, server_default=func.now())
