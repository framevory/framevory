"""External buckets for the uploads of an organization.

Revision ID: 0015
Revises: 0014
Create Date: 2026-12-27 14:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0015"
down_revision: str | None = "0014"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

RLS_STATEMENTS = [
    "ALTER TABLE upload_stores ENABLE ROW LEVEL SECURITY",
    """CREATE POLICY upload_stores_tenant ON upload_stores
       USING (tenant_id = app_tenant_id()) WITH CHECK (tenant_id = app_tenant_id())""",
]


def upgrade() -> None:
    """Apply this revision."""
    op.create_table(
        "upload_stores",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("settings", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("credentials", sa.LargeBinary(), nullable=False),
        sa.Column("active", sa.Boolean(), nullable=False),
        sa.Column("created_by", sa.Uuid(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["created_by"],
            ["users.id"],
            name=op.f("fk_upload_stores_created_by_users"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["organizations.id"],
            name=op.f("fk_upload_stores_tenant_id_organizations"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_upload_stores")),
        sa.UniqueConstraint("tenant_id", "id", name=op.f("uq_upload_stores_tenant_id_id")),
    )
    op.create_index(
        "uq_upload_stores_active_tenant",
        "upload_stores",
        ["tenant_id"],
        unique=True,
        postgresql_where=sa.text("active"),
    )
    op.add_column("uploads", sa.Column("store_id", sa.Uuid(), nullable=True))
    op.create_foreign_key(
        op.f("fk_uploads_tenant_id_store_id_upload_stores"),
        "uploads",
        "upload_stores",
        ["tenant_id", "store_id"],
        ["tenant_id", "id"],
        ondelete="CASCADE",
    )
    for statement in RLS_STATEMENTS:
        op.execute(statement)


def downgrade() -> None:
    """Revert this revision; files in external buckets become unreadable."""
    op.drop_constraint(
        op.f("fk_uploads_tenant_id_store_id_upload_stores"), "uploads", type_="foreignkey"
    )
    op.drop_column("uploads", "store_id")
    op.drop_table("upload_stores")
