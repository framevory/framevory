from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from uuid import UUID

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    ForeignKey,
    Index,
    Numeric,
    SmallInteger,
    String,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from framevory.common.clock import utcnow
from framevory.common.ids import uuid7
from framevory.db.base import Base

DEFAULT_WARN_PERCENT = 80


class UsageKind(StrEnum):
    """What a usage entry counts."""

    IMAGE_INDEXED = "image_indexed"
    VIDEO_SECONDS_INDEXED = "video_seconds_indexed"
    EGRESS_BYTES = "egress_bytes"
    STORAGE_BYTES = "storage_bytes"


USAGE_KIND_CHECK = "kind IN ({})".format(", ".join(f"'{kind}'" for kind in UsageKind))


class OrganizationQuota(Base):
    """Limits that an instance admin sets for one organization; null means unlimited."""

    __tablename__ = "organization_quotas"
    __table_args__ = (
        CheckConstraint("warn_percent BETWEEN 1 AND 100", name="warn_percent"),
        CheckConstraint(
            "(ai_cost_per_month IS NULL) = (ai_currency IS NULL)", name="ai_cost_currency"
        ),
    )

    tenant_id: Mapped[UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), primary_key=True
    )
    storage_bytes: Mapped[int | None] = mapped_column(BigInteger)
    images_per_month: Mapped[int | None]
    video_minutes_per_month: Mapped[int | None]
    ai_cost_per_month: Mapped[Decimal | None] = mapped_column(Numeric(18, 2))
    ai_currency: Mapped[str | None] = mapped_column(String(3))
    warn_percent: Mapped[int] = mapped_column(SmallInteger, default=DEFAULT_WARN_PERCENT)
    updated_by: Mapped[UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    updated_at: Mapped[datetime] = mapped_column(
        default=utcnow, server_default=func.now(), onupdate=utcnow
    )


class UsageEntry(Base):
    """One metered amount; entries are never changed, a release is a negative entry."""

    __tablename__ = "usage_records"
    __table_args__ = (
        CheckConstraint(USAGE_KIND_CHECK, name="kind"),
        UniqueConstraint("tenant_id", "kind", "key"),
        Index("ix_usage_records_tenant_id_kind_occurred_at", "tenant_id", "kind", "occurred_at"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid7)
    tenant_id: Mapped[UUID] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"))
    kind: Mapped[str] = mapped_column(String(32))
    quantity: Mapped[int] = mapped_column(BigInteger)
    key: Mapped[str] = mapped_column(String(255))
    occurred_at: Mapped[datetime] = mapped_column(
        default=utcnow,
        server_default=func.now(),  # client default avoids RETURNING blocked by RLS
    )
