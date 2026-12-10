"""Organization deletion.

Revision ID: 0012
Revises: 0011
Create Date: 2026-12-10 22:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0012"
down_revision: str | None = "0011"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

PURGE = """CREATE FUNCTION purge_organization(tenant uuid) RETURNS boolean
   LANGUAGE plpgsql VOLATILE SECURITY DEFINER SET search_path = public, pg_temp
   AS $$
   BEGIN
     IF current_setting('app.worker', true) IS DISTINCT FROM 'on' THEN
       RAISE EXCEPTION 'purge_organization runs only in a worker';
     END IF;
     DELETE FROM organizations WHERE id = tenant AND deleted_at IS NOT NULL;
     RETURN FOUND;
   END $$"""


def upgrade() -> None:
    """Apply this revision."""
    op.add_column(
        "organizations", sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.execute(PURGE)


def downgrade() -> None:
    """Revert this revision; pending deletions are forgotten."""
    op.execute("DROP FUNCTION IF EXISTS purge_organization(uuid)")
    op.drop_column("organizations", "deleted_at")
