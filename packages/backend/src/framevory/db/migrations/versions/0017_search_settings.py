"""Search method that an instance admin selects, and the size of the largest library.

Revision ID: 0017
Revises: 0016
Create Date: 2026-12-27 22:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0017"
down_revision: str | None = "0016"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

LARGEST_LIBRARY = """CREATE FUNCTION largest_library() RETURNS bigint
   LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp
   AS $$ SELECT coalesce(max(library.files), 0)
         FROM (SELECT count(*) AS files FROM assets
               WHERE status NOT IN ('deleted', 'missing') GROUP BY tenant_id) library
         WHERE app_is_instance_admin() $$"""


def upgrade() -> None:
    """Apply this revision."""
    op.create_table(
        "search_settings",
        sa.Column("id", sa.Integer(), autoincrement=False, nullable=False),
        sa.Column("method", sa.String(length=16), nullable=False),
        sa.Column("compared_files", sa.Integer(), nullable=False),
        sa.Column("updated_by", sa.Uuid(), nullable=True),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("id = 1", name=op.f("ck_search_settings_single_row")),
        sa.CheckConstraint(
            "method IN ('combined', 'embeddings', 'ai')", name=op.f("ck_search_settings_method")
        ),
        sa.CheckConstraint(
            "compared_files BETWEEN 5 AND 200", name=op.f("ck_search_settings_compared_files")
        ),
        sa.ForeignKeyConstraint(
            ["updated_by"],
            ["users.id"],
            name=op.f("fk_search_settings_updated_by_users"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_search_settings")),
    )
    op.execute("ALTER TABLE search_settings ENABLE ROW LEVEL SECURITY")
    op.execute("CREATE POLICY search_settings_read ON search_settings FOR SELECT USING (true)")
    op.execute(
        "CREATE POLICY search_settings_write ON search_settings"
        " USING (app_is_instance_admin()) WITH CHECK (app_is_instance_admin())"
    )
    op.execute(LARGEST_LIBRARY)


def downgrade() -> None:
    """Revert this revision; the selected method is removed."""
    op.execute("DROP FUNCTION IF EXISTS largest_library()")
    op.drop_table("search_settings")
