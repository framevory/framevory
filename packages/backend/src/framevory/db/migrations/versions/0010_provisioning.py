"""Service tokens and organization suspension.

Revision ID: 0010
Revises: 0009
Create Date: 2026-12-10 12:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0010"
down_revision: str | None = "0009"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

DUE_SOURCES = """CREATE OR REPLACE FUNCTION
   due_source_refs(sync_interval interval, max_rows integer)
   RETURNS TABLE(tenant_id uuid, source_id uuid)
   LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp
   AS $$ SELECT s.tenant_id, s.id FROM sources s
         JOIN organizations o ON o.id = s.tenant_id
         WHERE s.kind <> 'managed' AND s.status <> 'paused'
           AND s.last_error_code IS DISTINCT FROM 'credentials_revoked'
           {suspension}
           AND NOT EXISTS (SELECT 1 FROM sync_runs r
                           WHERE r.source_id = s.id AND r.started_at > now() - sync_interval)
         ORDER BY s.last_sync_at NULLS FIRST LIMIT max_rows $$"""


def upgrade() -> None:
    """Apply this revision."""
    op.create_table(
        "service_tokens",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=100), nullable=False),
        sa.Column("token_hash", sa.LargeBinary(length=32), nullable=False),
        sa.Column("scopes", postgresql.ARRAY(sa.String(length=32)), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("last_used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_service_tokens")),
        sa.UniqueConstraint("token_hash", name=op.f("uq_service_tokens_token_hash")),
    )
    op.create_index(
        "uq_service_tokens_name",
        "service_tokens",
        ["name"],
        unique=True,
        postgresql_where=sa.text("revoked_at IS NULL"),
    )
    op.add_column(
        "organizations", sa.Column("suspended_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.execute(DUE_SOURCES.format(suspension="AND o.suspended_at IS NULL"))


def downgrade() -> None:
    """Revert this revision; service tokens and suspensions are removed."""
    op.execute(DUE_SOURCES.format(suspension=""))
    op.drop_column("organizations", "suspended_at")
    op.drop_index("uq_service_tokens_name", table_name="service_tokens")
    op.drop_table("service_tokens")
