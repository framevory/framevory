from datetime import datetime
from enum import StrEnum
from uuid import UUID

from sqlalchemy import BigInteger, CheckConstraint, ForeignKey, Index, String, func
from sqlalchemy.orm import Mapped, mapped_column

from framevory.common.clock import utcnow
from framevory.common.ids import uuid7
from framevory.db.base import Base


class ExportStatus(StrEnum):
    """Where an organization export is in its life."""

    PENDING = "pending"
    RUNNING = "running"
    READY = "ready"
    FAILED = "failed"
    EXPIRED = "expired"


ACTIVE_EXPORT_STATES = (ExportStatus.PENDING, ExportStatus.RUNNING)
EXPORT_STATUS_CHECK = "status IN ({})".format(", ".join(f"'{status}'" for status in ExportStatus))


class OrganizationExport(Base):
    """One ZIP file with the uploads and the metadata of an organization."""

    __tablename__ = "organization_exports"
    __table_args__ = (
        CheckConstraint(EXPORT_STATUS_CHECK, name="status"),
        Index("ix_organization_exports_tenant_id_created_at", "tenant_id", "created_at"),
        Index("ix_organization_exports_status_expires_at", "status", "expires_at"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid7)
    tenant_id: Mapped[UUID] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"))
    status: Mapped[str] = mapped_column(String(16), default=ExportStatus.PENDING)
    requested_by: Mapped[UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    requested_via: Mapped[str | None] = mapped_column(String(100))
    key: Mapped[str | None] = mapped_column(String(1024))
    size: Mapped[int | None] = mapped_column(BigInteger)
    asset_count: Mapped[int | None]
    file_count: Mapped[int | None]
    error_code: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(default=utcnow, server_default=func.now())
    finished_at: Mapped[datetime | None]
    expires_at: Mapped[datetime | None]
