"""Apps of cloud providers that an instance admin enters.

Revision ID: 0014
Revises: 0013
Create Date: 2026-12-27 10:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0014"
down_revision: str | None = "0013"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

RLS_STATEMENTS = [
    "ALTER TABLE connector_apps ENABLE ROW LEVEL SECURITY",
    "CREATE POLICY connector_apps_read ON connector_apps FOR SELECT USING (true)",
    """CREATE POLICY connector_apps_write ON connector_apps
       USING (app_is_instance_admin()) WITH CHECK (app_is_instance_admin())""",
]


def upgrade() -> None:
    """Apply this revision."""
    op.create_table(
        "connector_apps",
        sa.Column("provider", sa.String(length=16), nullable=False),
        sa.Column("client_id", sa.String(length=255), nullable=False),
        sa.Column("client_secret", sa.LargeBinary(), nullable=False),
        sa.Column("tenant", sa.String(length=100), nullable=True),
        sa.Column("updated_by", sa.Uuid(), nullable=True),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "provider IN ('google_drive', 'microsoft')", name=op.f("ck_connector_apps_provider")
        ),
        sa.ForeignKeyConstraint(
            ["updated_by"],
            ["users.id"],
            name=op.f("fk_connector_apps_updated_by_users"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("provider", name=op.f("pk_connector_apps")),
    )
    for statement in RLS_STATEMENTS:
        op.execute(statement)


def downgrade() -> None:
    """Revert this revision; the entered apps are removed."""
    op.drop_table("connector_apps")
