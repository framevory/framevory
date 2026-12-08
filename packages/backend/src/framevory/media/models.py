from datetime import datetime
from enum import StrEnum
from typing import Any
from uuid import UUID

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    CheckConstraint,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    LargeBinary,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    false,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from framevory.common.clock import utcnow
from framevory.common.ids import uuid7
from framevory.db.base import Base

ASSET_FK = (["tenant_id", "asset_id"], ["assets.tenant_id", "assets.id"])


class DerivativeKind(StrEnum):
    """Images generated from an original."""

    THUMBNAIL = "thumbnail"
    PREVIEW = "preview"


class DuplicateKind(StrEnum):
    """Why two assets look like duplicates."""

    EXACT = "exact"
    SIMILAR = "similar"


class DuplicateStatus(StrEnum):
    """Review state of a duplicate candidate."""

    OPEN = "open"
    DISMISSED = "dismissed"


class Derivative(Base):
    """A generated image of an asset, stored in managed storage."""

    __tablename__ = "derivatives"
    __table_args__ = (
        ForeignKeyConstraint(*ASSET_FK, ondelete="CASCADE"),
        CheckConstraint("kind IN ('thumbnail', 'preview')", name="kind"),
    )

    tenant_id: Mapped[UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), primary_key=True
    )
    asset_id: Mapped[UUID] = mapped_column(primary_key=True)
    kind: Mapped[str] = mapped_column(String(16), primary_key=True)
    key: Mapped[str] = mapped_column(String(1024))
    version: Mapped[str] = mapped_column(String(16))
    media_type: Mapped[str] = mapped_column(String(127))
    width: Mapped[int]
    height: Mapped[int]
    size: Mapped[int]
    created_at: Mapped[datetime] = mapped_column(default=utcnow, server_default=func.now())


class Description(Base):
    """The validated AI description of an asset and what produced it."""

    __tablename__ = "descriptions"
    __table_args__ = (ForeignKeyConstraint(*ASSET_FK, ondelete="CASCADE"),)

    tenant_id: Mapped[UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), primary_key=True
    )
    asset_id: Mapped[UUID] = mapped_column(primary_key=True)
    version: Mapped[str] = mapped_column(String(16))
    provider: Mapped[str] = mapped_column(String(16))
    model: Mapped[str] = mapped_column(String(200))
    model_revision: Mapped[str | None] = mapped_column(String(200))
    prompt_version: Mapped[str] = mapped_column(String(32))
    input_sha256: Mapped[str] = mapped_column(String(64))
    language: Mapped[str] = mapped_column(String(35))
    data: Mapped[dict[str, Any]]
    text: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(default=utcnow, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        default=utcnow, server_default=func.now(), onupdate=utcnow
    )


class EmbeddingProfile(Base):
    """One vector space: every vector of a profile comes from the same model and size."""

    __tablename__ = "embedding_profiles"
    __table_args__ = (
        Index(
            "ix_embedding_profiles_active",
            "active",
            unique=True,
            postgresql_where=text("active"),
        ),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid7)
    name: Mapped[str] = mapped_column(String(63), unique=True)
    model: Mapped[str] = mapped_column(String(200))
    dimensions: Mapped[int] = mapped_column(SmallInteger)
    normalization: Mapped[str] = mapped_column(String(16), default="l2")
    active: Mapped[bool] = mapped_column(default=False, server_default=false())
    created_at: Mapped[datetime] = mapped_column(default=utcnow, server_default=func.now())


class Embedding(Base):
    """The vector of an asset's description in one profile."""

    __tablename__ = "embeddings"
    __table_args__ = (ForeignKeyConstraint(*ASSET_FK, ondelete="CASCADE"),)

    tenant_id: Mapped[UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), primary_key=True
    )
    asset_id: Mapped[UUID] = mapped_column(primary_key=True)
    profile_id: Mapped[UUID] = mapped_column(
        ForeignKey("embedding_profiles.id", ondelete="CASCADE"), primary_key=True
    )
    text_sha256: Mapped[bytes] = mapped_column(LargeBinary(32))
    vector: Mapped[list[float]] = mapped_column(Vector())
    created_at: Mapped[datetime] = mapped_column(default=utcnow, server_default=func.now())


class DuplicateCandidate(Base):
    """Two assets of one organization that may be the same picture; never deleted automatically."""

    __tablename__ = "duplicate_candidates"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "first_id"], ["assets.tenant_id", "assets.id"], ondelete="CASCADE"
        ),
        ForeignKeyConstraint(
            ["tenant_id", "second_id"], ["assets.tenant_id", "assets.id"], ondelete="CASCADE"
        ),
        UniqueConstraint("tenant_id", "first_id", "second_id"),
        CheckConstraint("first_id < second_id", name="order"),
        CheckConstraint("kind IN ('exact', 'similar')", name="kind"),
        CheckConstraint("status IN ('open', 'dismissed')", name="status"),
        Index("ix_duplicate_candidates_tenant_id_second_id", "tenant_id", "second_id"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid7)
    tenant_id: Mapped[UUID] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"))
    first_id: Mapped[UUID]
    second_id: Mapped[UUID]
    kind: Mapped[str] = mapped_column(String(16))
    distance: Mapped[int] = mapped_column(SmallInteger)
    status: Mapped[str] = mapped_column(String(16), default=DuplicateStatus.OPEN)
    reviewed_by: Mapped[UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(default=utcnow, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        default=utcnow, server_default=func.now(), onupdate=utcnow
    )
