"""AI providers of the instance that an instance admin enters.

Revision ID: 0016
Revises: 0015
Create Date: 2026-12-27 18:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0016"
down_revision: str | None = "0015"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLES = ("ai_connections", "ai_task_choices", "ai_policy")


def _changed(table: str) -> list[sa.Column[object] | sa.ForeignKeyConstraint]:
    """Return the columns that tell who changed a row and when."""
    return [
        sa.Column("updated_by", sa.Uuid(), nullable=True),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["updated_by"],
            ["users.id"],
            name=op.f(f"fk_{table}_updated_by_users"),
            ondelete="SET NULL",
        ),
    ]


def upgrade() -> None:
    """Apply this revision."""
    op.create_table(
        "ai_connections",
        sa.Column("id", sa.String(length=64), nullable=False),
        sa.Column("provider", sa.String(length=16), nullable=False),
        sa.Column("name", sa.String(length=100), nullable=True),
        sa.Column("base_url", sa.String(length=2048), nullable=True),
        sa.Column("credentials", sa.LargeBinary(), nullable=True),
        *_changed("ai_connections"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_ai_connections")),
    )
    op.create_table(
        "ai_task_choices",
        sa.Column("task", sa.String(length=16), nullable=False),
        sa.Column("connection_id", sa.String(length=64), nullable=False),
        sa.Column("model", sa.String(length=200), nullable=False),
        sa.Column("fallback_connection_id", sa.String(length=64), nullable=True),
        sa.Column("fallback_model", sa.String(length=200), nullable=True),
        sa.Column("currency", sa.String(length=3), nullable=True),
        sa.Column("input_price", sa.Numeric(precision=12, scale=6), nullable=True),
        sa.Column("output_price", sa.Numeric(precision=12, scale=6), nullable=True),
        *_changed("ai_task_choices"),
        sa.CheckConstraint(
            "task IN ('vision', 'assistant', 'transcription')", name=op.f("ck_ai_task_choices_task")
        ),
        sa.PrimaryKeyConstraint("task", name=op.f("pk_ai_task_choices")),
    )
    op.create_table(
        "ai_policy",
        sa.Column("id", sa.Integer(), autoincrement=False, nullable=False),
        sa.Column("mode", sa.String(length=16), nullable=False),
        sa.Column("allow_org_overrides", sa.Boolean(), nullable=False),
        sa.Column("org_providers", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("org_endpoints", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        *_changed("ai_policy"),
        sa.CheckConstraint("id = 1", name=op.f("ck_ai_policy_single_row")),
        sa.CheckConstraint(
            "mode IN ('external', 'hybrid', 'local')", name=op.f("ck_ai_policy_mode")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_ai_policy")),
    )
    for table in TABLES:
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"CREATE POLICY {table}_read ON {table} FOR SELECT USING (true)")
        op.execute(
            f"CREATE POLICY {table}_write ON {table}"
            " USING (app_is_instance_admin()) WITH CHECK (app_is_instance_admin())"
        )


def downgrade() -> None:
    """Revert this revision; the entered settings are removed."""
    for table in reversed(TABLES):
        op.drop_table(table)
