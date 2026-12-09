from datetime import datetime
from enum import StrEnum
from typing import Any
from uuid import UUID

from sqlalchemy import (
    CheckConstraint,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    LargeBinary,
    String,
    Text,
    UniqueConstraint,
    false,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from framevory.common.ids import uuid7
from framevory.db.base import Base


class SourceKind(StrEnum):
    """Where a source's files live."""

    MANAGED = "managed"
    LOCAL = "local"
    S3 = "s3"
    GOOGLE_DRIVE = "google_drive"
    MICROSOFT = "microsoft"


CLOUD_KINDS = frozenset({SourceKind.GOOGLE_DRIVE, SourceKind.MICROSOFT})
MAX_PRINCIPAL_LENGTH = 320


class SourceAccess(StrEnum):
    """Who can see a source's assets besides organization admins."""

    ORGANIZATION = "organization"
    RESTRICTED = "restricted"


class SourceStatus(StrEnum):
    """Whether a source is synchronized."""

    ACTIVE = "active"
    PAUSED = "paused"
    ERROR = "error"


class Source(Base):
    """A place that holds an organization's original files; Framevory never writes to it."""

    __tablename__ = "sources"
    __table_args__ = (
        UniqueConstraint("tenant_id", "name"),
        UniqueConstraint("tenant_id", "id"),
        CheckConstraint(
            "kind IN ('managed', 'local', 's3', 'google_drive', 'microsoft')", name="kind"
        ),
        CheckConstraint("access IN ('organization', 'restricted')", name="access"),
        CheckConstraint("status IN ('active', 'paused', 'error')", name="status"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid7)
    tenant_id: Mapped[UUID] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"))
    kind: Mapped[str] = mapped_column(String(16))
    name: Mapped[str] = mapped_column(String(200))
    settings: Mapped[dict[str, Any]] = mapped_column(default=dict)
    credentials: Mapped[bytes | None] = mapped_column(LargeBinary)
    access: Mapped[str] = mapped_column(String(16), default=SourceAccess.ORGANIZATION)
    status: Mapped[str] = mapped_column(String(16), default=SourceStatus.ACTIVE)
    last_error_code: Mapped[str | None] = mapped_column(String(64))
    last_sync_at: Mapped[datetime | None]
    sync_cursor: Mapped[str | None] = mapped_column(Text)
    full_scan_at: Mapped[datetime | None]
    upstream_acl: Mapped[bool] = mapped_column(default=False, server_default=false())
    created_by: Mapped[UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now(), onupdate=func.now())


def credentials_context(source: Source) -> bytes:
    """Bind sealed credentials to their source."""
    return f"source:{source.tenant_id}:{source.id}".encode()


class SourceGrant(Base):
    """A group that can see a restricted source."""

    __tablename__ = "source_grants"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "source_id"], ["sources.tenant_id", "sources.id"], ondelete="CASCADE"
        ),
        ForeignKeyConstraint(
            ["tenant_id", "group_id"], ["groups.tenant_id", "groups.id"], ondelete="CASCADE"
        ),
    )

    tenant_id: Mapped[UUID]
    source_id: Mapped[UUID] = mapped_column(primary_key=True)
    group_id: Mapped[UUID] = mapped_column(primary_key=True, index=True)


class SyncRun(Base):
    """One scan of a source; an unfinished run resumes from its cursor."""

    __tablename__ = "sync_runs"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "source_id"], ["sources.tenant_id", "sources.id"], ondelete="CASCADE"
        ),
        CheckConstraint("status IN ('running', 'succeeded', 'failed')", name="status"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid7)
    tenant_id: Mapped[UUID]
    source_id: Mapped[UUID] = mapped_column(index=True)
    status: Mapped[str] = mapped_column(String(16), default="running")
    cursor: Mapped[str | None] = mapped_column(String(4096))
    seen: Mapped[int] = mapped_column(default=0)
    added: Mapped[int] = mapped_column(default=0)
    updated: Mapped[int] = mapped_column(default=0)
    missing: Mapped[int] = mapped_column(default=0)
    error_code: Mapped[str | None] = mapped_column(String(64))
    started_at: Mapped[datetime] = mapped_column(server_default=func.now())
    finished_at: Mapped[datetime | None]


class SourceFolder(Base):
    """A folder of the synced tree of a cloud source; changes elsewhere are ignored."""

    __tablename__ = "source_folders"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "source_id"], ["sources.tenant_id", "sources.id"], ondelete="CASCADE"
        ),
    )

    tenant_id: Mapped[UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), primary_key=True
    )
    source_id: Mapped[UUID] = mapped_column(primary_key=True)
    folder_id: Mapped[str] = mapped_column(String(255), primary_key=True)
    parent_id: Mapped[str | None] = mapped_column(String(255))
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class AssetPrincipal(Base):
    """Someone who may read a file in its cloud source, such as email:ana@example.com."""

    __tablename__ = "asset_principals"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "asset_id"], ["assets.tenant_id", "assets.id"], ondelete="CASCADE"
        ),
        Index("ix_asset_principals_tenant_id_principal", "tenant_id", "principal"),
    )

    tenant_id: Mapped[UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), primary_key=True
    )
    asset_id: Mapped[UUID] = mapped_column(primary_key=True)
    principal: Mapped[str] = mapped_column(String(MAX_PRINCIPAL_LENGTH), primary_key=True)


class GroupPrincipal(Base):
    """An upstream group that an admin mapped to a Framevory group."""

    __tablename__ = "group_principals"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "group_id"], ["groups.tenant_id", "groups.id"], ondelete="CASCADE"
        ),
        Index("ix_group_principals_tenant_id_principal", "tenant_id", "principal"),
    )

    tenant_id: Mapped[UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), primary_key=True
    )
    group_id: Mapped[UUID] = mapped_column(primary_key=True)
    principal: Mapped[str] = mapped_column(String(MAX_PRINCIPAL_LENGTH), primary_key=True)
