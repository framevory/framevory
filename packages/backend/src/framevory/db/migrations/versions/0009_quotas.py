"""Organization quotas and the usage ledger.

Revision ID: 0009
Revises: 0008
Create Date: 2026-12-10 12:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0009"
down_revision: str | None = "0008"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

USAGE_KINDS = "'image_indexed', 'video_seconds_indexed', 'egress_bytes', 'storage_bytes'"
FUNCTIONS = [
    """CREATE FUNCTION managed_bytes(tenant uuid) RETURNS bigint
       LANGUAGE sql STABLE SET search_path = public, pg_temp
       AS $$ SELECT coalesce(sum(a.size), 0)::bigint FROM assets a
             JOIN sources s ON s.tenant_id = a.tenant_id AND s.id = a.source_id
             WHERE a.tenant_id = tenant AND s.kind = 'managed' $$""",
    """CREATE FUNCTION organization_usage(tenant uuid, since timestamptz)
       RETURNS TABLE(stored_bytes bigint, reserved_bytes bigint, images bigint,
                     video_seconds bigint)
       LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp
       AS $$ SELECT managed_bytes(tenant),
                    (SELECT coalesce(sum(u.size), 0)::bigint FROM uploads u
                     WHERE u.tenant_id = tenant AND u.status IN ('open', 'verifying')),
                    (SELECT coalesce(sum(r.quantity), 0)::bigint FROM usage_records r
                     WHERE r.tenant_id = tenant AND r.kind = 'image_indexed'
                       AND r.occurred_at >= since),
                    (SELECT coalesce(sum(r.quantity), 0)::bigint FROM usage_records r
                     WHERE r.tenant_id = tenant AND r.kind = 'video_seconds_indexed'
                       AND r.occurred_at >= since)
             WHERE tenant = app_tenant_id() OR app_is_instance_admin()
                OR current_setting('app.worker', true) = 'on' $$""",
    """CREATE FUNCTION organization_ai_cost(tenant uuid, since timestamptz)
       RETURNS TABLE(currency text, cost numeric)
       LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp
       AS $$ SELECT e.currency::text, sum(e.estimated_cost) FROM usage_events e
             WHERE e.tenant_id = tenant AND e.created_at >= since
               AND e.estimated_cost IS NOT NULL
               AND (tenant = app_tenant_id() OR app_is_instance_admin()
                    OR current_setting('app.worker', true) = 'on')
             GROUP BY e.currency ORDER BY e.currency $$""",
    """CREATE FUNCTION record_storage_snapshots(day date) RETURNS integer
       LANGUAGE sql VOLATILE SECURITY DEFINER SET search_path = public, pg_temp
       AS $$ WITH added AS (
               INSERT INTO usage_records (id, tenant_id, kind, quantity, key, occurred_at)
               SELECT gen_random_uuid(), o.id, 'storage_bytes', managed_bytes(o.id),
                      day::text, now()
               FROM organizations o
               ON CONFLICT (tenant_id, kind, key) DO NOTHING RETURNING 1)
             SELECT count(*)::integer FROM added $$""",
]
RLS_STATEMENTS = [
    "ALTER TABLE organization_quotas ENABLE ROW LEVEL SECURITY",
    """CREATE POLICY organization_quotas_read ON organization_quotas FOR SELECT
       USING (tenant_id = app_tenant_id() OR app_is_instance_admin())""",
    """CREATE POLICY organization_quotas_write ON organization_quotas
       USING (app_is_instance_admin()) WITH CHECK (app_is_instance_admin())""",
    "ALTER TABLE usage_records ENABLE ROW LEVEL SECURITY",
    """CREATE POLICY usage_records_read ON usage_records FOR SELECT
       USING (tenant_id = app_tenant_id() OR app_is_instance_admin())""",
    """CREATE POLICY usage_records_write ON usage_records FOR INSERT
       WITH CHECK (tenant_id = app_tenant_id())""",
]


def upgrade() -> None:
    """Apply this revision."""
    op.create_table(
        "organization_quotas",
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("storage_bytes", sa.BigInteger(), nullable=True),
        sa.Column("images_per_month", sa.Integer(), nullable=True),
        sa.Column("video_minutes_per_month", sa.Integer(), nullable=True),
        sa.Column("ai_cost_per_month", sa.Numeric(precision=18, scale=2), nullable=True),
        sa.Column("ai_currency", sa.String(length=3), nullable=True),
        sa.Column("warn_percent", sa.SmallInteger(), nullable=False),
        sa.Column("updated_by", sa.Uuid(), nullable=True),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "(ai_cost_per_month IS NULL) = (ai_currency IS NULL)",
            name=op.f("ck_organization_quotas_ai_cost_currency"),
        ),
        sa.CheckConstraint(
            "warn_percent BETWEEN 1 AND 100", name=op.f("ck_organization_quotas_warn_percent")
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["organizations.id"],
            name=op.f("fk_organization_quotas_tenant_id_organizations"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["updated_by"],
            ["users.id"],
            name=op.f("fk_organization_quotas_updated_by_users"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("tenant_id", name=op.f("pk_organization_quotas")),
    )
    op.create_table(
        "usage_records",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("kind", sa.String(length=32), nullable=False),
        sa.Column("quantity", sa.BigInteger(), nullable=False),
        sa.Column("key", sa.String(length=255), nullable=False),
        sa.Column(
            "occurred_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(f"kind IN ({USAGE_KINDS})", name=op.f("ck_usage_records_kind")),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["organizations.id"],
            name=op.f("fk_usage_records_tenant_id_organizations"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_usage_records")),
        sa.UniqueConstraint(
            "tenant_id", "kind", "key", name=op.f("uq_usage_records_tenant_id_kind_key")
        ),
    )
    op.create_index(
        "ix_usage_records_tenant_id_kind_occurred_at",
        "usage_records",
        ["tenant_id", "kind", "occurred_at"],
    )
    for statement in RLS_STATEMENTS + FUNCTIONS:
        op.execute(statement)


def downgrade() -> None:
    """Revert this revision; quotas and metered usage are removed."""
    for function in (
        "record_storage_snapshots(date)",
        "organization_ai_cost(uuid, timestamptz)",
        "organization_usage(uuid, timestamptz)",
        "managed_bytes(uuid)",
    ):
        op.execute(f"DROP FUNCTION {function}")
    op.drop_index("ix_usage_records_tenant_id_kind_occurred_at", table_name="usage_records")
    op.drop_table("usage_records")
    op.drop_table("organization_quotas")
