"""Update settings, the newest release and the history of updates.

Revision ID: 0020
Revises: 0019
Create Date: 2026-12-27 23:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0020"
down_revision: str | None = "0019"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

NOW = sa.text("now()")
POLICIES = [
    "ALTER TABLE update_settings ENABLE ROW LEVEL SECURITY",
    "CREATE POLICY update_settings_read ON update_settings FOR SELECT USING (true)",
    """CREATE POLICY update_settings_write ON update_settings
       USING (app_is_instance_admin()) WITH CHECK (app_is_instance_admin())""",
    "ALTER TABLE update_release ENABLE ROW LEVEL SECURITY",
    """CREATE POLICY update_release_read ON update_release FOR SELECT
       USING (app_is_instance_admin() OR app_is_worker())""",
    """CREATE POLICY update_release_write ON update_release
       USING (app_is_worker()) WITH CHECK (app_is_worker())""",
    "ALTER TABLE update_runs ENABLE ROW LEVEL SECURITY",
    """CREATE POLICY update_runs_access ON update_runs
       USING (app_is_instance_admin() OR app_is_worker())
       WITH CHECK (app_is_instance_admin() OR app_is_worker())""",
]


def upgrade() -> None:
    """Apply this revision."""
    op.create_table(
        "update_settings",
        sa.Column("id", sa.Integer(), autoincrement=False, nullable=False),
        sa.Column("check_enabled", sa.Boolean(), nullable=False),
        sa.Column("automatic", sa.Boolean(), nullable=False),
        sa.Column("hour", sa.Integer(), nullable=False),
        sa.Column("time_zone", sa.String(length=64), nullable=False),
        sa.Column("updated_by", sa.Uuid(), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=NOW, nullable=False),
        sa.CheckConstraint("id = 1", name=op.f("ck_update_settings_single_row")),
        sa.CheckConstraint("hour BETWEEN 0 AND 23", name=op.f("ck_update_settings_hour")),
        sa.ForeignKeyConstraint(
            ["updated_by"],
            ["users.id"],
            name=op.f("fk_update_settings_updated_by_users"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_update_settings")),
    )
    op.create_table(
        "update_release",
        sa.Column("id", sa.Integer(), autoincrement=False, nullable=False),
        sa.Column("checked_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("error_code", sa.String(length=64), nullable=True),
        sa.Column("version", sa.String(length=64), nullable=True),
        sa.Column("highlights", postgresql.ARRAY(sa.Text()), server_default="{}", nullable=False),
        sa.Column("page_url", sa.String(length=500), nullable=True),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("id = 1", name=op.f("ck_update_release_single_row")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_update_release")),
    )
    op.create_table(
        "update_runs",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("trigger", sa.String(length=16), nullable=False),
        sa.Column("from_version", sa.String(length=64), nullable=False),
        sa.Column("to_version", sa.String(length=64), nullable=False),
        sa.Column("state", sa.String(length=16), nullable=False),
        sa.Column("step", sa.String(length=16), nullable=False),
        sa.Column("started_by", sa.Uuid(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=NOW, nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=NOW, nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "trigger IN ('button', 'automatic', 'command')", name=op.f("ck_update_runs_trigger")
        ),
        sa.CheckConstraint(
            "state IN ('requested', 'running', 'succeeded', 'failed')",
            name=op.f("ck_update_runs_state"),
        ),
        sa.ForeignKeyConstraint(
            ["started_by"],
            ["users.id"],
            name=op.f("fk_update_runs_started_by_users"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_update_runs")),
    )
    op.create_index("ix_update_runs_created_at", "update_runs", ["created_at"])
    for statement in POLICIES:
        op.execute(statement)


def downgrade() -> None:
    """Revert this revision; the settings and the history of updates are removed."""
    op.drop_table("update_runs")
    op.drop_table("update_release")
    op.drop_table("update_settings")
