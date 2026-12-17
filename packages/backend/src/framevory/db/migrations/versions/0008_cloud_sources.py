"""Cloud sources: delta cursors, synced folders and upstream permissions.

Revision ID: 0008
Revises: 0007
Create Date: 2026-12-10 09:00:00.000000
"""

from collections.abc import Sequence
from datetime import datetime

import sqlalchemy as sa
from alembic import op

revision: str = "0008"
down_revision: str | None = "0007"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TENANT_TABLES = ("source_folders", "asset_principals", "group_principals")
ALL_KINDS = "'managed', 'local', 's3', 'google_drive', 'microsoft'"
LOCAL_KINDS = "'managed', 'local', 's3'"
DUE_SOURCES = """CREATE FUNCTION due_source_refs(sync_interval interval, max_rows integer)
   RETURNS TABLE(tenant_id uuid, source_id uuid)
   LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp
   AS $$ SELECT s.tenant_id, s.id FROM sources s
         WHERE s.kind <> 'managed' AND s.status <> 'paused'
           AND s.last_error_code IS DISTINCT FROM 'credentials_revoked'
           AND NOT EXISTS (SELECT 1 FROM sync_runs r
                           WHERE r.source_id = s.id AND r.started_at > now() - sync_interval)
         ORDER BY s.last_sync_at NULLS FIRST LIMIT max_rows $$"""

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


def _set_source_kinds(kinds: str) -> None:
    """Replace the allowed source kinds."""
    op.drop_constraint(op.f("ck_sources_kind"), "sources", type_="check")
    op.create_check_constraint(op.f("ck_sources_kind"), "sources", f"kind IN ({kinds})")


def upgrade() -> None:
    """Apply this revision."""
    _set_source_kinds(ALL_KINDS)
    op.add_column("sources", sa.Column("sync_cursor", sa.Text(), nullable=True))
    op.add_column("sources", sa.Column("full_scan_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column(
        "sources",
        sa.Column("upstream_acl", sa.Boolean(), server_default=sa.false(), nullable=False),
    )
    op.create_table(
        "source_folders",
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("source_id", sa.Uuid(), nullable=False),
        sa.Column("folder_id", sa.String(length=255), nullable=False),
        sa.Column("parent_id", sa.String(length=255), nullable=True),
        _timestamp("created_at"),
        sa.ForeignKeyConstraint(
            ["tenant_id", "source_id"],
            ["sources.tenant_id", "sources.id"],
            name=op.f("fk_source_folders_tenant_id_source_id_sources"),
            ondelete="CASCADE",
        ),
        _tenant_fk("source_folders"),
        sa.PrimaryKeyConstraint(
            "tenant_id", "source_id", "folder_id", name=op.f("pk_source_folders")
        ),
    )
    op.create_table(
        "asset_principals",
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("asset_id", sa.Uuid(), nullable=False),
        sa.Column("principal", sa.String(length=320), nullable=False),
        sa.ForeignKeyConstraint(
            ["tenant_id", "asset_id"],
            ["assets.tenant_id", "assets.id"],
            name=op.f("fk_asset_principals_tenant_id_asset_id_assets"),
            ondelete="CASCADE",
        ),
        _tenant_fk("asset_principals"),
        sa.PrimaryKeyConstraint(
            "tenant_id", "asset_id", "principal", name=op.f("pk_asset_principals")
        ),
    )
    op.create_index(
        "ix_asset_principals_tenant_id_principal", "asset_principals", ["tenant_id", "principal"]
    )
    op.create_table(
        "group_principals",
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("group_id", sa.Uuid(), nullable=False),
        sa.Column("principal", sa.String(length=320), nullable=False),
        sa.ForeignKeyConstraint(
            ["tenant_id", "group_id"],
            ["groups.tenant_id", "groups.id"],
            name=op.f("fk_group_principals_tenant_id_group_id_groups"),
            ondelete="CASCADE",
        ),
        _tenant_fk("group_principals"),
        sa.PrimaryKeyConstraint(
            "tenant_id", "group_id", "principal", name=op.f("pk_group_principals")
        ),
    )
    op.create_index(
        "ix_group_principals_tenant_id_principal", "group_principals", ["tenant_id", "principal"]
    )
    for statement in RLS_STATEMENTS:
        op.execute(statement)
    op.execute(DUE_SOURCES)


def downgrade() -> None:
    """Revert this revision; cloud sources and their assets are removed with their kinds."""
    op.execute("DROP FUNCTION due_source_refs(interval, integer)")
    op.drop_index("ix_group_principals_tenant_id_principal", table_name="group_principals")
    op.drop_table("group_principals")
    op.drop_index("ix_asset_principals_tenant_id_principal", table_name="asset_principals")
    op.drop_table("asset_principals")
    op.drop_table("source_folders")
    op.execute("DELETE FROM sources WHERE kind IN ('google_drive', 'microsoft')")
    op.drop_column("sources", "upstream_acl")
    op.drop_column("sources", "full_scan_at")
    op.drop_column("sources", "sync_cursor")
    _set_source_kinds(LOCAL_KINDS)
