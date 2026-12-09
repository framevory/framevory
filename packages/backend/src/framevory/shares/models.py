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
    false,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from framevory.common.clock import utcnow
from framevory.common.ids import uuid7
from framevory.db.base import Base

TARGET_CHECK = (
    "num_nonnulls(asset_id, collection_id, event_id) = 1"
    " AND (target_type = 'asset') = (asset_id IS NOT NULL)"
    " AND (target_type = 'collection') = (collection_id IS NOT NULL)"
    " AND (target_type = 'event') = (event_id IS NOT NULL)"
)


class ShareTarget(StrEnum):
    """What a share link opens."""

    ASSET = "asset"
    COLLECTION = "collection"
    EVENT = "event"


class Share(Base):
    """An expiring link to assets for people without an account; stored as a token hash."""

    __tablename__ = "shares"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "asset_id"], ["assets.tenant_id", "assets.id"], ondelete="CASCADE"
        ),
        ForeignKeyConstraint(
            ["tenant_id", "collection_id"],
            ["collections.tenant_id", "collections.id"],
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "event_id"], ["events.tenant_id", "events.id"], ondelete="CASCADE"
        ),
        CheckConstraint(TARGET_CHECK, name="target"),
        Index("ix_shares_tenant_id_created_by", "tenant_id", "created_by"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid7)
    tenant_id: Mapped[UUID] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"))
    created_by: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    target_type: Mapped[str] = mapped_column(String(16))
    asset_id: Mapped[UUID | None]
    collection_id: Mapped[UUID | None]
    event_id: Mapped[UUID | None]
    token_hash: Mapped[bytes] = mapped_column(LargeBinary(32), unique=True)
    password_hash: Mapped[str | None] = mapped_column(String(255))
    allow_download: Mapped[bool] = mapped_column(default=False, server_default=false())
    expires_at: Mapped[datetime]
    revoked_at: Mapped[datetime | None]
    revoked_by: Mapped[UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    last_opened_at: Mapped[datetime | None]
    open_count: Mapped[int] = mapped_column(default=0, server_default="0")
    created_at: Mapped[datetime] = mapped_column(default=utcnow, server_default=func.now())

    @property
    def target_id(self) -> UUID:
        """Return the id of what the link opens; the table allows exactly one target."""
        target = self.asset_id or self.collection_id or self.event_id
        if target is None:
            raise ValueError("A share has no target")
        return target
