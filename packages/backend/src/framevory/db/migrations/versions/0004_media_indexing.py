"""Media indexing: asset metadata, derivatives, descriptions, embeddings and duplicates.

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-08 23:30:00.000000
"""

from collections.abc import Sequence
from datetime import datetime

import pgvector.sqlalchemy
import sqlalchemy as sa
from alembic import op

revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TENANT_TABLES = ("derivatives", "descriptions", "embeddings", "duplicate_candidates")

RLS_STATEMENTS = [
    statement
    for table in TENANT_TABLES
    for statement in (
        f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY",
        f"""CREATE POLICY {table}_tenant ON {table}
            USING (tenant_id = app_tenant_id()) WITH CHECK (tenant_id = app_tenant_id())""",
    )
]

ASSET_COLUMNS = (
    sa.Column("error_code", sa.String(length=64), nullable=True),
    sa.Column("width", sa.Integer(), nullable=True),
    sa.Column("height", sa.Integer(), nullable=True),
    sa.Column("orientation", sa.SmallInteger(), nullable=True),
    sa.Column("captured_at", sa.DateTime(timezone=True), nullable=True),
    sa.Column("latitude", sa.Numeric(precision=9, scale=6), nullable=True),
    sa.Column("longitude", sa.Numeric(precision=9, scale=6), nullable=True),
    sa.Column("phash", sa.BigInteger(), nullable=True),
    sa.Column("indexed_at", sa.DateTime(timezone=True), nullable=True),
)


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


def _asset_fk(table: str, column: str = "asset_id") -> sa.ForeignKeyConstraint:
    """Return the tenant-scoped asset foreign key of a table."""
    return sa.ForeignKeyConstraint(
        ["tenant_id", column],
        ["assets.tenant_id", "assets.id"],
        name=op.f(f"fk_{table}_tenant_id_{column}_assets"),
        ondelete="CASCADE",
    )


def upgrade() -> None:
    """Apply this revision."""
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")
    for column in ASSET_COLUMNS:
        op.add_column("assets", column)
    op.create_check_constraint(
        op.f("ck_assets_orientation"), "assets", "orientation BETWEEN 1 AND 8"
    )
    op.create_index("ix_assets_tenant_id_sha256", "assets", ["tenant_id", "sha256"])
    op.create_table(
        "derivatives",
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("asset_id", sa.Uuid(), nullable=False),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("key", sa.String(length=1024), nullable=False),
        sa.Column("version", sa.String(length=16), nullable=False),
        sa.Column("media_type", sa.String(length=127), nullable=False),
        sa.Column("width", sa.Integer(), nullable=False),
        sa.Column("height", sa.Integer(), nullable=False),
        sa.Column("size", sa.Integer(), nullable=False),
        _timestamp("created_at"),
        sa.CheckConstraint("kind IN ('thumbnail', 'preview')", name=op.f("ck_derivatives_kind")),
        _asset_fk("derivatives"),
        _tenant_fk("derivatives"),
        sa.PrimaryKeyConstraint("tenant_id", "asset_id", "kind", name=op.f("pk_derivatives")),
    )
    op.create_table(
        "descriptions",
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("asset_id", sa.Uuid(), nullable=False),
        sa.Column("version", sa.String(length=16), nullable=False),
        sa.Column("provider", sa.String(length=16), nullable=False),
        sa.Column("model", sa.String(length=200), nullable=False),
        sa.Column("model_revision", sa.String(length=200), nullable=True),
        sa.Column("prompt_version", sa.String(length=32), nullable=False),
        sa.Column("input_sha256", sa.String(length=64), nullable=False),
        sa.Column("language", sa.String(length=35), nullable=False),
        sa.Column("data", sa.dialects.postgresql.JSONB(), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        _timestamp("created_at"),
        _timestamp("updated_at"),
        _asset_fk("descriptions"),
        _tenant_fk("descriptions"),
        sa.PrimaryKeyConstraint("tenant_id", "asset_id", name=op.f("pk_descriptions")),
    )
    op.create_table(
        "embedding_profiles",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=63), nullable=False),
        sa.Column("model", sa.String(length=200), nullable=False),
        sa.Column("dimensions", sa.SmallInteger(), nullable=False),
        sa.Column("normalization", sa.String(length=16), nullable=False),
        _timestamp("created_at"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_embedding_profiles")),
        sa.UniqueConstraint("name", name=op.f("uq_embedding_profiles_name")),
    )
    op.create_table(
        "embeddings",
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("asset_id", sa.Uuid(), nullable=False),
        sa.Column("profile_id", sa.Uuid(), nullable=False),
        sa.Column("text_sha256", sa.LargeBinary(length=32), nullable=False),
        sa.Column("vector", pgvector.sqlalchemy.Vector(), nullable=False),
        _timestamp("created_at"),
        sa.ForeignKeyConstraint(
            ["profile_id"],
            ["embedding_profiles.id"],
            name=op.f("fk_embeddings_profile_id_embedding_profiles"),
            ondelete="CASCADE",
        ),
        _asset_fk("embeddings"),
        _tenant_fk("embeddings"),
        sa.PrimaryKeyConstraint("tenant_id", "asset_id", "profile_id", name=op.f("pk_embeddings")),
    )
    op.create_table(
        "duplicate_candidates",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("first_id", sa.Uuid(), nullable=False),
        sa.Column("second_id", sa.Uuid(), nullable=False),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("distance", sa.SmallInteger(), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("reviewed_by", sa.Uuid(), nullable=True),
        _timestamp("created_at"),
        _timestamp("updated_at"),
        sa.CheckConstraint("first_id < second_id", name=op.f("ck_duplicate_candidates_order")),
        sa.CheckConstraint(
            "kind IN ('exact', 'similar')", name=op.f("ck_duplicate_candidates_kind")
        ),
        sa.CheckConstraint(
            "status IN ('open', 'dismissed')", name=op.f("ck_duplicate_candidates_status")
        ),
        _asset_fk("duplicate_candidates", "first_id"),
        _asset_fk("duplicate_candidates", "second_id"),
        sa.ForeignKeyConstraint(
            ["reviewed_by"],
            ["users.id"],
            name=op.f("fk_duplicate_candidates_reviewed_by_users"),
            ondelete="SET NULL",
        ),
        _tenant_fk("duplicate_candidates"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_duplicate_candidates")),
        sa.UniqueConstraint(
            "tenant_id",
            "first_id",
            "second_id",
            name=op.f("uq_duplicate_candidates_tenant_id_first_id_second_id"),
        ),
    )
    op.create_index(
        "ix_duplicate_candidates_tenant_id_second_id",
        "duplicate_candidates",
        ["tenant_id", "second_id"],
    )
    for statement in RLS_STATEMENTS:
        op.execute(statement)


def downgrade() -> None:
    """Revert this revision; the vector extension stays installed."""
    op.drop_index("ix_duplicate_candidates_tenant_id_second_id", table_name="duplicate_candidates")
    for table in ("duplicate_candidates", "embeddings", "embedding_profiles", "descriptions"):
        op.drop_table(table)
    op.drop_table("derivatives")
    op.drop_index("ix_assets_tenant_id_sha256", table_name="assets")
    op.drop_constraint(op.f("ck_assets_orientation"), "assets", type_="check")
    for column in reversed(ASSET_COLUMNS):
        op.drop_column("assets", column.name)
