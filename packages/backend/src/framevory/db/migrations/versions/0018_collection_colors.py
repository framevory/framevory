"""One color for each collection.

Revision ID: 0018
Revises: 0017
Create Date: 2026-12-27 23:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0018"
down_revision: str | None = "0017"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

EXISTING_COLLECTIONS = """UPDATE collections SET color =
   (ARRAY['blue', 'clay', 'teal', 'violet', 'pink', 'sand'])[1 + (numbered.position - 1) % 6]
   FROM (SELECT id, row_number() OVER (PARTITION BY tenant_id ORDER BY created_at, id) AS position
         FROM collections) numbered
   WHERE numbered.id = collections.id"""


def upgrade() -> None:
    """Apply this revision; existing collections get the colors in turn."""
    op.add_column("collections", sa.Column("color", sa.String(length=16), nullable=True))
    op.execute(EXISTING_COLLECTIONS)
    op.alter_column("collections", "color", nullable=False)
    op.create_check_constraint(
        op.f("ck_collections_color"),
        "collections",
        "color IN ('blue', 'clay', 'teal', 'violet', 'pink', 'sand')",
    )


def downgrade() -> None:
    """Revert this revision; the colors are removed."""
    op.drop_constraint(op.f("ck_collections_color"), "collections", type_="check")
    op.drop_column("collections", "color")
