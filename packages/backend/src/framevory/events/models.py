from datetime import datetime
from enum import StrEnum
from uuid import UUID

from sqlalchemy import (
    CheckConstraint,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    LargeBinary,
    String,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from framevory.common.clock import utcnow
from framevory.common.ids import uuid7
from framevory.db.base import Base


class EventStatus(StrEnum):
    """Review state of an event; suggestions become events only when a person confirms them."""

    SUGGESTED = "suggested"
    CONFIRMED = "confirmed"
    DISMISSED = "dismissed"


class EventOrigin(StrEnum):
    """Who started an event."""

    SUGGESTED = "suggested"
    MANUAL = "manual"


class Event(Base):
    """A group of assets from one occasion."""

    __tablename__ = "events"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id"),
        CheckConstraint("status IN ('suggested', 'confirmed', 'dismissed')", name="status"),
        CheckConstraint("origin IN ('suggested', 'manual')", name="origin"),
        Index("ix_events_tenant_id_status_starts_at", "tenant_id", "status", "starts_at"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid7)
    tenant_id: Mapped[UUID] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(String(200))
    description: Mapped[str] = mapped_column(String(2000), default="", server_default="")
    status: Mapped[str] = mapped_column(String(16), default=EventStatus.CONFIRMED)
    origin: Mapped[str] = mapped_column(String(16), default=EventOrigin.MANUAL)
    fingerprint: Mapped[bytes | None] = mapped_column(LargeBinary(32))
    starts_at: Mapped[datetime | None]
    ends_at: Mapped[datetime | None]
    created_by: Mapped[UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    confirmed_by: Mapped[UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    confirmed_at: Mapped[datetime | None]
    created_at: Mapped[datetime] = mapped_column(default=utcnow, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        default=utcnow, server_default=func.now(), onupdate=utcnow
    )


class EventAsset(Base):
    """An asset that belongs to an event."""

    __tablename__ = "event_assets"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "event_id"], ["events.tenant_id", "events.id"], ondelete="CASCADE"
        ),
        ForeignKeyConstraint(
            ["tenant_id", "asset_id"], ["assets.tenant_id", "assets.id"], ondelete="CASCADE"
        ),
        Index("ix_event_assets_tenant_id_asset_id", "tenant_id", "asset_id"),
    )

    tenant_id: Mapped[UUID]
    event_id: Mapped[UUID] = mapped_column(primary_key=True)
    asset_id: Mapped[UUID] = mapped_column(primary_key=True)
    added_at: Mapped[datetime] = mapped_column(default=utcnow, server_default=func.now())
