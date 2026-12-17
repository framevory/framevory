"""Organization exports.

Revision ID: 0011
Revises: 0010
Create Date: 2026-12-10 18:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0011"
down_revision: str | None = "0010"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

STATUSES = "'pending', 'running', 'ready', 'failed', 'expired'"
STATEMENTS = [
    "ALTER TABLE organization_exports ENABLE ROW LEVEL SECURITY",
    """CREATE POLICY organization_exports_tenant ON organization_exports
       USING (tenant_id = app_tenant_id()) WITH CHECK (tenant_id = app_tenant_id())""",
    """CREATE FUNCTION expired_export_refs(max_rows integer)
       RETURNS TABLE(tenant_id uuid, export_id uuid)
       LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp
       AS $$ SELECT e.tenant_id, e.id FROM organization_exports e
             WHERE e.status = 'ready' AND e.expires_at < now()
             ORDER BY e.expires_at LIMIT max_rows $$""",
]


def upgrade() -> None:
    """Apply this revision."""
    op.create_table(
        "organization_exports",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("requested_by", sa.Uuid(), nullable=True),
        sa.Column("requested_via", sa.String(length=100), nullable=True),
        sa.Column("key", sa.String(length=1024), nullable=True),
        sa.Column("size", sa.BigInteger(), nullable=True),
        sa.Column("asset_count", sa.Integer(), nullable=True),
        sa.Column("file_count", sa.Integer(), nullable=True),
        sa.Column("error_code", sa.String(length=64), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(f"status IN ({STATUSES})", name=op.f("ck_organization_exports_status")),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["organizations.id"],
            name=op.f("fk_organization_exports_tenant_id_organizations"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["requested_by"],
            ["users.id"],
            name=op.f("fk_organization_exports_requested_by_users"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_organization_exports")),
    )
    op.create_index(
        "ix_organization_exports_tenant_id_created_at",
        "organization_exports",
        ["tenant_id", "created_at"],
    )
    op.create_index(
        "ix_organization_exports_status_expires_at",
        "organization_exports",
        ["status", "expires_at"],
    )
    for statement in STATEMENTS:
        op.execute(statement)


def downgrade() -> None:
    """Revert this revision; export records are removed, archives stay in the bucket."""
    op.execute("DROP FUNCTION IF EXISTS expired_export_refs(integer)")
    op.drop_index("ix_organization_exports_status_expires_at", table_name="organization_exports")
    op.drop_index("ix_organization_exports_tenant_id_created_at", table_name="organization_exports")
    op.drop_table("organization_exports")
