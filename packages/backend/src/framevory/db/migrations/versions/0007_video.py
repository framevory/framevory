"""Video: durations, stream metadata, scene and speech segments and their vectors.

Revision ID: 0007
Revises: 0006
Create Date: 2026-12-09 18:00:00.000000
"""

from collections.abc import Sequence
from datetime import datetime

import pgvector.sqlalchemy
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0007"
down_revision: str | None = "0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TENANT_TABLES = ("videos", "video_segments", "segment_embeddings")
TRANSCRIPT_CHECK = (
    "transcript_status IN ('none', 'silent', 'unavailable', 'pending', 'done', 'failed')"
)

RLS_STATEMENTS = [
    statement
    for table in TENANT_TABLES
    for statement in (
        f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY",
        f"""CREATE POLICY {table}_tenant ON {table}
            USING (tenant_id = app_tenant_id()) WITH CHECK (tenant_id = app_tenant_id())""",
    )
]


def _timestamp(name: str) -> sa.Column[datetime]:
    """Return a timestamp column that defaults to the current time."""
    return sa.Column(
        name, sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
    )


def _tenant_fk(table: str) -> sa.ForeignKeyConstraint:
    """Return the organization foreign key of a tenant table."""
    return sa.ForeignKeyConstraint(
        ["tenant_id"],
        ["organizations.id"],
        name=op.f(f"fk_{table}_tenant_id_organizations"),
        ondelete="CASCADE",
    )


def _asset_fk(table: str) -> sa.ForeignKeyConstraint:
    """Return the tenant-scoped asset foreign key of a table."""
    return sa.ForeignKeyConstraint(
        ["tenant_id", "asset_id"],
        ["assets.tenant_id", "assets.id"],
        name=op.f(f"fk_{table}_tenant_id_asset_id_assets"),
        ondelete="CASCADE",
    )


def _set_derivative_kinds(kinds: str) -> None:
    """Replace the allowed derivative kinds."""
    op.drop_constraint(op.f("ck_derivatives_kind"), "derivatives", type_="check")
    op.create_check_constraint(op.f("ck_derivatives_kind"), "derivatives", f"kind IN ({kinds})")


def upgrade() -> None:
    """Apply this revision."""
    op.add_column("assets", sa.Column("duration_ms", sa.Integer(), nullable=True))
    _set_derivative_kinds("'thumbnail', 'preview', 'proxy'")
    op.alter_column("derivatives", "size", type_=sa.BigInteger(), existing_nullable=False)
    op.create_table(
        "videos",
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("asset_id", sa.Uuid(), nullable=False),
        sa.Column("version", sa.String(length=16), nullable=False),
        sa.Column("container", sa.String(length=100), nullable=False),
        sa.Column("video_codec", sa.String(length=64), nullable=False),
        sa.Column("audio_codec", sa.String(length=64), nullable=True),
        sa.Column("frame_rate", sa.Double(), nullable=True),
        sa.Column("audio", postgresql.JSONB(), nullable=False),
        sa.Column("proxy_error", sa.String(length=64), nullable=True),
        sa.Column("transcript_status", sa.String(length=16), nullable=False),
        sa.Column("transcript_provider", sa.String(length=16), nullable=True),
        sa.Column("transcript_model", sa.String(length=200), nullable=True),
        sa.Column("transcript_language", sa.String(length=35), nullable=True),
        _timestamp("created_at"),
        _timestamp("updated_at"),
        sa.CheckConstraint(TRANSCRIPT_CHECK, name=op.f("ck_videos_transcript_status")),
        _asset_fk("videos"),
        _tenant_fk("videos"),
        sa.PrimaryKeyConstraint("tenant_id", "asset_id", name=op.f("pk_videos")),
    )
    op.create_table(
        "video_segments",
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("asset_id", sa.Uuid(), nullable=False),
        sa.Column("version", sa.String(length=16), nullable=False),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("start_ms", sa.Integer(), nullable=False),
        sa.Column("end_ms", sa.Integer(), nullable=False),
        sa.Column("keyframe_key", sa.String(length=1024), nullable=True),
        sa.Column("keyframe_width", sa.Integer(), nullable=True),
        sa.Column("keyframe_height", sa.Integer(), nullable=True),
        sa.Column("keyframe_size", sa.Integer(), nullable=True),
        sa.Column("caption", postgresql.JSONB(), nullable=True),
        sa.Column("text", sa.Text(), server_default="", nullable=False),
        sa.Column(
            "document",
            postgresql.TSVECTOR(),
            sa.Computed("to_tsvector('english'::regconfig, text)", persisted=True),
            nullable=False,
        ),
        _timestamp("created_at"),
        _timestamp("updated_at"),
        sa.CheckConstraint("kind IN ('scene', 'speech')", name=op.f("ck_video_segments_kind")),
        sa.CheckConstraint(
            "start_ms >= 0 AND end_ms > start_ms", name=op.f("ck_video_segments_span")
        ),
        _asset_fk("video_segments"),
        _tenant_fk("video_segments"),
        sa.PrimaryKeyConstraint("tenant_id", "id", name=op.f("pk_video_segments")),
        sa.UniqueConstraint(
            "tenant_id",
            "asset_id",
            "kind",
            "position",
            name=op.f("uq_video_segments_tenant_id_asset_id_kind_position"),
        ),
    )
    op.create_index(
        "ix_video_segments_document", "video_segments", ["document"], postgresql_using="gin"
    )
    op.create_table(
        "segment_embeddings",
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("segment_id", sa.Uuid(), nullable=False),
        sa.Column("profile_id", sa.Uuid(), nullable=False),
        sa.Column("text_sha256", sa.LargeBinary(length=32), nullable=False),
        sa.Column("vector", pgvector.sqlalchemy.Vector(), nullable=False),
        _timestamp("created_at"),
        sa.ForeignKeyConstraint(
            ["profile_id"],
            ["embedding_profiles.id"],
            name=op.f("fk_segment_embeddings_profile_id_embedding_profiles"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "segment_id"],
            ["video_segments.tenant_id", "video_segments.id"],
            name=op.f("fk_segment_embeddings_tenant_id_segment_id_video_segments"),
            ondelete="CASCADE",
        ),
        _tenant_fk("segment_embeddings"),
        sa.PrimaryKeyConstraint(
            "tenant_id", "segment_id", "profile_id", name=op.f("pk_segment_embeddings")
        ),
    )
    for statement in RLS_STATEMENTS:
        op.execute(statement)


def downgrade() -> None:
    """Revert this revision; proxy derivatives are removed with their kind."""
    op.drop_table("segment_embeddings")
    op.drop_index("ix_video_segments_document", table_name="video_segments")
    op.drop_table("video_segments")
    op.drop_table("videos")
    op.execute("DELETE FROM derivatives WHERE kind = 'proxy'")
    op.alter_column("derivatives", "size", type_=sa.Integer(), existing_nullable=False)
    _set_derivative_kinds("'thumbnail', 'preview'")
    op.drop_column("assets", "duration_ms")
