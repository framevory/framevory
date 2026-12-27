"""Indexes for the order of the library by name and by date.

Revision ID: 0019
Revises: 0018
Create Date: 2026-12-27 23:30:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0019"
down_revision: str | None = "0018"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Apply this revision."""
    op.create_index(
        "ix_assets_tenant_id_name", "assets", ["tenant_id", sa.text("lower(name)"), "id"]
    )
    op.create_index(
        "ix_assets_tenant_id_date",
        "assets",
        ["tenant_id", sa.text("coalesce(captured_at, modified_at, created_at)"), "id"],
    )


def downgrade() -> None:
    """Revert this revision."""
    op.drop_index("ix_assets_tenant_id_date", table_name="assets")
    op.drop_index("ix_assets_tenant_id_name", table_name="assets")
