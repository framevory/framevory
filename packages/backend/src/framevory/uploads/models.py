from datetime import datetime
from enum import StrEnum
from typing import Any
from uuid import UUID

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    LargeBinary,
    String,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from framevory.common.ids import uuid7
from framevory.db.base import Base

STATUS_CHECK = "status IN ('open', 'verifying', 'completed', 'failed', 'aborted')"


class UploadStatus(StrEnum):
    """Lifecycle of a resumable upload."""

    OPEN = "open"
    VERIFYING = "verifying"
    COMPLETED = "completed"
    FAILED = "failed"
    ABORTED = "aborted"


class UploadStore(Base):
    """An external bucket for the uploads of an organization; new uploads go to the active one."""

    __tablename__ = "upload_stores"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id"),
        Index(
            "uq_upload_stores_active_tenant",
            "tenant_id",
            unique=True,
            postgresql_where=text("active"),
        ),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid7)
    tenant_id: Mapped[UUID] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"))
    settings: Mapped[dict[str, Any]]
    credentials: Mapped[bytes] = mapped_column(LargeBinary)
    active: Mapped[bool]
    created_by: Mapped[UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now(), onupdate=func.now())


class Upload(Base):
    """A resumable upload into the upload storage; it becomes an asset after verification.

    Without a store, the file is in the managed bucket.
    """

    __tablename__ = "uploads"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "source_id"], ["sources.tenant_id", "sources.id"], ondelete="CASCADE"
        ),
        ForeignKeyConstraint(
            ["tenant_id", "store_id"],
            ["upload_stores.tenant_id", "upload_stores.id"],
            ondelete="CASCADE",
        ),
        UniqueConstraint("tenant_id", "id"),
        UniqueConstraint("tenant_id", "created_by", "idempotency_key"),
        CheckConstraint(STATUS_CHECK, name="status"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid7)
    tenant_id: Mapped[UUID] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"))
    source_id: Mapped[UUID]
    store_id: Mapped[UUID | None]
    created_by: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    idempotency_key: Mapped[str] = mapped_column(String(128))
    name: Mapped[str] = mapped_column(String(1024))
    declared_type: Mapped[str] = mapped_column(String(127))
    size: Mapped[int] = mapped_column(BigInteger)
    sha256: Mapped[bytes] = mapped_column(LargeBinary(32))
    part_size: Mapped[int] = mapped_column(BigInteger)
    part_count: Mapped[int]
    multipart_id: Mapped[str] = mapped_column(String(1024))
    status: Mapped[str] = mapped_column(String(16), default=UploadStatus.OPEN)
    error_code: Mapped[str | None] = mapped_column(String(64))
    asset_id: Mapped[UUID | None]
    expires_at: Mapped[datetime]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    completed_at: Mapped[datetime | None]


class UploadPart(Base):
    """A part that the server stored after checking its size and checksum."""

    __tablename__ = "upload_parts"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "upload_id"], ["uploads.tenant_id", "uploads.id"], ondelete="CASCADE"
        ),
    )

    tenant_id: Mapped[UUID]
    upload_id: Mapped[UUID] = mapped_column(primary_key=True)
    number: Mapped[int] = mapped_column(primary_key=True)
    size: Mapped[int] = mapped_column(BigInteger)
    sha256: Mapped[bytes] = mapped_column(LargeBinary(32))
    etag: Mapped[str] = mapped_column(String(255))
