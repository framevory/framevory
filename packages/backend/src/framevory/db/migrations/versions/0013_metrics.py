"""Instance metrics.

Revision ID: 0013
Revises: 0012
Create Date: 2026-12-11 09:00:00.000000
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0013"
down_revision: str | None = "0012"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

METRICS = """CREATE FUNCTION instance_metrics(since timestamptz)
   RETURNS TABLE(metric text, label text, value numeric)
   LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp
   AS $$ SELECT m.metric, m.label, m.value FROM (
           SELECT 'assets' AS metric, a.status::text AS label, count(*)::numeric AS value
           FROM assets a GROUP BY a.status
           UNION ALL
           SELECT 'organizations',
                  CASE WHEN o.deleted_at IS NOT NULL THEN 'deleting'
                       WHEN o.suspended_at IS NOT NULL THEN 'suspended'
                       ELSE 'active' END,
                  count(*)::numeric
           FROM organizations o GROUP BY 2
           UNION ALL
           SELECT 'stored_bytes', '', coalesce(sum(a.size), 0)::numeric
           FROM assets a JOIN sources s ON s.tenant_id = a.tenant_id AND s.id = a.source_id
           WHERE s.kind = 'managed'
           UNION ALL
           SELECT 'ai_cost', e.currency::text, sum(e.estimated_cost)
           FROM usage_events e
           WHERE e.created_at >= since AND e.estimated_cost IS NOT NULL
             AND e.currency IS NOT NULL
           GROUP BY e.currency) m
         WHERE app_is_instance_admin()
         ORDER BY m.metric, m.label $$"""


def upgrade() -> None:
    """Apply this revision."""
    op.execute(METRICS)


def downgrade() -> None:
    """Revert this revision."""
    op.execute("DROP FUNCTION IF EXISTS instance_metrics(timestamptz)")
