"""Dashboards: policies, favorites, collections, events, people tags, shares and captions.

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-09 12:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0006"
down_revision: str | None = "0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TARGET_CHECK = (
    "num_nonnulls(asset_id, collection_id, event_id) = 1"
    " AND (target_type = 'asset') = (asset_id IS NOT NULL)"
    " AND (target_type = 'collection') = (collection_id IS NOT NULL)"
    " AND (target_type = 'event') = (event_id IS NOT NULL)"
)

TENANT_TABLES = (
    "org_policies",
    "collections",
    "collection_assets",
    "collection_grants",
    "events",
    "event_assets",
    "people",
    "asset_people",
)

DOCUMENT_REFRESH = """CREATE OR REPLACE FUNCTION search_document_refresh(
       p_tenant uuid, p_asset uuid) RETURNS void
   LANGUAGE sql SET search_path = public, pg_temp AS $$
   INSERT INTO search_documents AS target
          (tenant_id, asset_id, name, folder, content, document, updated_at)
   SELECT a.tenant_id, a.id, n.v, f.v, h.v || c.v,
          setweight(n.v, 'A') || setweight(h.v, 'A') || setweight(c.v, 'B')
          || setweight(f.v, 'C'), now()
   FROM assets a
   JOIN sources s ON s.tenant_id = a.tenant_id AND s.id = a.source_id
   LEFT JOIN descriptions d ON d.tenant_id = a.tenant_id AND d.asset_id = a.id
   CROSS JOIN LATERAL (SELECT to_tsvector('english',
          regexp_replace(a.name, '[[:punct:][:space:]]+', ' ', 'g')) AS v) n
   CROSS JOIN LATERAL (SELECT CASE WHEN s.kind = 'managed' THEN ''::tsvector
          ELSE to_tsvector('english', regexp_replace(
              regexp_replace(a.external_id, '[^/]*$', ''),
              '[[:punct:][:space:]]+', ' ', 'g')) END AS v) f
   CROSS JOIN LATERAL (SELECT to_tsvector('english', coalesce(a.caption, '')) AS v) h
   CROSS JOIN LATERAL (SELECT to_tsvector('english', coalesce(d.text, '')) AS v) c
   WHERE a.tenant_id = p_tenant AND a.id = p_asset
   ON CONFLICT (tenant_id, asset_id) DO UPDATE SET
          name = excluded.name, folder = excluded.folder, content = excluded.content,
          document = excluded.document, updated_at = excluded.updated_at
   $$"""

PREVIOUS_DOCUMENT_REFRESH = """CREATE OR REPLACE FUNCTION search_document_refresh(
       p_tenant uuid, p_asset uuid) RETURNS void
   LANGUAGE sql SET search_path = public, pg_temp AS $$
   INSERT INTO search_documents AS target
          (tenant_id, asset_id, name, folder, content, document, updated_at)
   SELECT a.tenant_id, a.id, n.v, f.v, c.v,
          setweight(n.v, 'A') || setweight(c.v, 'B') || setweight(f.v, 'C'), now()
   FROM assets a
   JOIN sources s ON s.tenant_id = a.tenant_id AND s.id = a.source_id
   LEFT JOIN descriptions d ON d.tenant_id = a.tenant_id AND d.asset_id = a.id
   CROSS JOIN LATERAL (SELECT to_tsvector('english',
          regexp_replace(a.name, '[[:punct:][:space:]]+', ' ', 'g')) AS v) n
   CROSS JOIN LATERAL (SELECT CASE WHEN s.kind = 'managed' THEN ''::tsvector
          ELSE to_tsvector('english', regexp_replace(
              regexp_replace(a.external_id, '[^/]*$', ''),
              '[[:punct:][:space:]]+', ' ', 'g')) END AS v) f
   CROSS JOIN LATERAL (SELECT to_tsvector('english', coalesce(d.text, '')) AS v) c
   WHERE a.tenant_id = p_tenant AND a.id = p_asset
   ON CONFLICT (tenant_id, asset_id) DO UPDATE SET
          name = excluded.name, folder = excluded.folder, content = excluded.content,
          document = excluded.document, updated_at = excluded.updated_at
   $$"""

ASSET_TRIGGER = """CREATE TRIGGER search_document_asset
   AFTER INSERT OR UPDATE OF name, external_id, source_id{columns}
   ON assets FOR EACH ROW EXECUTE FUNCTION search_document_asset_changed()"""

JOB_FUNCTIONS = [
    """CREATE FUNCTION job_overview()
       RETURNS TABLE(kind text, state text, jobs bigint, oldest_due timestamptz)
       LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp
       AS $$ SELECT j.kind::text, j.state::text, count(*), min(j.run_after)
             FROM jobs j GROUP BY j.kind, j.state ORDER BY j.kind, j.state $$""",
    """CREATE FUNCTION recent_failed_jobs(max_rows integer)
       RETURNS TABLE(id uuid, tenant_id uuid, kind text, error_code text, attempt integer,
                     finished_at timestamptz)
       LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp
       AS $$ SELECT j.id, j.tenant_id, j.kind::text, j.error_code::text, j.attempt, j.finished_at
             FROM jobs j WHERE j.state = 'failed'
             ORDER BY j.finished_at DESC NULLS LAST LIMIT max_rows $$""",
]

RLS_STATEMENTS = [
    """CREATE FUNCTION app_share_token_hash() RETURNS bytea LANGUAGE sql STABLE
       AS $$ SELECT decode(NULLIF(current_setting('app.share_token_hash', true), ''), 'hex') $$""",
    "ALTER TABLE shares ENABLE ROW LEVEL SECURITY",
    """CREATE POLICY shares_access ON shares
       USING (tenant_id = app_tenant_id() OR token_hash = app_share_token_hash())
       WITH CHECK (tenant_id = app_tenant_id())""",
    "ALTER TABLE favorites ENABLE ROW LEVEL SECURITY",
    """CREATE POLICY favorites_owner ON favorites
       USING (tenant_id = app_tenant_id() AND user_id = app_user_id())
       WITH CHECK (tenant_id = app_tenant_id() AND user_id = app_user_id())""",
    *[
        statement
        for table in TENANT_TABLES
        for statement in (
            f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY",
            f"""CREATE POLICY {table}_tenant ON {table}
                USING (tenant_id = app_tenant_id()) WITH CHECK (tenant_id = app_tenant_id())""",
        )
    ],
]


def upgrade() -> None:
    """Apply this revision."""
    op.create_table(
        "collections",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("description", sa.String(length=2000), server_default="", nullable=False),
        sa.Column("restricted", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("created_by", sa.Uuid(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["created_by"],
            ["users.id"],
            name=op.f("fk_collections_created_by_users"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["organizations.id"],
            name=op.f("fk_collections_tenant_id_organizations"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_collections")),
        sa.UniqueConstraint("tenant_id", "id", name=op.f("uq_collections_tenant_id_id")),
        sa.UniqueConstraint("tenant_id", "name", name=op.f("uq_collections_tenant_id_name")),
    )
    op.create_table(
        "events",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("description", sa.String(length=2000), server_default="", nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("origin", sa.String(length=16), nullable=False),
        sa.Column("fingerprint", sa.LargeBinary(length=32), nullable=True),
        sa.Column("starts_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("ends_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_by", sa.Uuid(), nullable=True),
        sa.Column("confirmed_by", sa.Uuid(), nullable=True),
        sa.Column("confirmed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("origin IN ('suggested', 'manual')", name=op.f("ck_events_origin")),
        sa.CheckConstraint(
            "status IN ('suggested', 'confirmed', 'dismissed')", name=op.f("ck_events_status")
        ),
        sa.ForeignKeyConstraint(
            ["confirmed_by"],
            ["users.id"],
            name=op.f("fk_events_confirmed_by_users"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["created_by"],
            ["users.id"],
            name=op.f("fk_events_created_by_users"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["organizations.id"],
            name=op.f("fk_events_tenant_id_organizations"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_events")),
        sa.UniqueConstraint("tenant_id", "id", name=op.f("uq_events_tenant_id_id")),
    )
    op.create_index(
        "ix_events_tenant_id_status_starts_at",
        "events",
        ["tenant_id", "status", "starts_at"],
        unique=False,
    )
    op.create_table(
        "org_policies",
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("sharing_enabled", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column(
            "share_password_required", sa.Boolean(), server_default=sa.text("true"), nullable=False
        ),
        sa.Column("share_max_days", sa.SmallInteger(), server_default="30", nullable=False),
        sa.Column("viewer_downloads", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column(
            "people_tags_enabled", sa.Boolean(), server_default=sa.text("false"), nullable=False
        ),
        sa.Column("updated_by", sa.Uuid(), nullable=True),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "share_max_days BETWEEN 1 AND 365", name=op.f("ck_org_policies_share_max_days")
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["organizations.id"],
            name=op.f("fk_org_policies_tenant_id_organizations"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["updated_by"],
            ["users.id"],
            name=op.f("fk_org_policies_updated_by_users"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("tenant_id", name=op.f("pk_org_policies")),
    )
    op.create_table(
        "people",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("directory_ref", sa.String(length=200), nullable=True),
        sa.Column("created_by", sa.Uuid(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["created_by"],
            ["users.id"],
            name=op.f("fk_people_created_by_users"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["organizations.id"],
            name=op.f("fk_people_tenant_id_organizations"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_people")),
        sa.UniqueConstraint("tenant_id", "id", name=op.f("uq_people_tenant_id_id")),
    )
    op.create_index(
        "ix_people_tenant_id_directory_ref",
        "people",
        ["tenant_id", "directory_ref"],
        unique=True,
        postgresql_where=sa.text("directory_ref IS NOT NULL"),
    )
    op.create_table(
        "collection_grants",
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("collection_id", sa.Uuid(), nullable=False),
        sa.Column("group_id", sa.Uuid(), nullable=False),
        sa.ForeignKeyConstraint(
            ["tenant_id", "collection_id"],
            ["collections.tenant_id", "collections.id"],
            name=op.f("fk_collection_grants_tenant_id_collection_id_collections"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "group_id"],
            ["groups.tenant_id", "groups.id"],
            name=op.f("fk_collection_grants_tenant_id_group_id_groups"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("collection_id", "group_id", name=op.f("pk_collection_grants")),
    )
    op.create_index(
        op.f("ix_collection_grants_group_id"), "collection_grants", ["group_id"], unique=False
    )
    op.create_table(
        "asset_people",
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("asset_id", sa.Uuid(), nullable=False),
        sa.Column("person_id", sa.Uuid(), nullable=False),
        sa.Column("tagged_by", sa.Uuid(), nullable=True),
        sa.Column(
            "tagged_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.ForeignKeyConstraint(
            ["tagged_by"],
            ["users.id"],
            name=op.f("fk_asset_people_tagged_by_users"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "asset_id"],
            ["assets.tenant_id", "assets.id"],
            name=op.f("fk_asset_people_tenant_id_asset_id_assets"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "person_id"],
            ["people.tenant_id", "people.id"],
            name=op.f("fk_asset_people_tenant_id_person_id_people"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("asset_id", "person_id", name=op.f("pk_asset_people")),
    )
    op.create_index(
        "ix_asset_people_tenant_id_person_id",
        "asset_people",
        ["tenant_id", "person_id"],
        unique=False,
    )
    op.create_table(
        "collection_assets",
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("collection_id", sa.Uuid(), nullable=False),
        sa.Column("asset_id", sa.Uuid(), nullable=False),
        sa.Column("added_by", sa.Uuid(), nullable=True),
        sa.Column(
            "added_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.ForeignKeyConstraint(
            ["added_by"],
            ["users.id"],
            name=op.f("fk_collection_assets_added_by_users"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "asset_id"],
            ["assets.tenant_id", "assets.id"],
            name=op.f("fk_collection_assets_tenant_id_asset_id_assets"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "collection_id"],
            ["collections.tenant_id", "collections.id"],
            name=op.f("fk_collection_assets_tenant_id_collection_id_collections"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("collection_id", "asset_id", name=op.f("pk_collection_assets")),
    )
    op.create_index(
        "ix_collection_assets_tenant_id_asset_id",
        "collection_assets",
        ["tenant_id", "asset_id"],
        unique=False,
    )
    op.create_table(
        "event_assets",
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("event_id", sa.Uuid(), nullable=False),
        sa.Column("asset_id", sa.Uuid(), nullable=False),
        sa.Column(
            "added_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "asset_id"],
            ["assets.tenant_id", "assets.id"],
            name=op.f("fk_event_assets_tenant_id_asset_id_assets"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "event_id"],
            ["events.tenant_id", "events.id"],
            name=op.f("fk_event_assets_tenant_id_event_id_events"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("event_id", "asset_id", name=op.f("pk_event_assets")),
    )
    op.create_index(
        "ix_event_assets_tenant_id_asset_id",
        "event_assets",
        ["tenant_id", "asset_id"],
        unique=False,
    )
    op.create_table(
        "favorites",
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("asset_id", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "asset_id"],
            ["assets.tenant_id", "assets.id"],
            name=op.f("fk_favorites_tenant_id_asset_id_assets"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "user_id"],
            ["memberships.tenant_id", "memberships.user_id"],
            name=op.f("fk_favorites_tenant_id_user_id_memberships"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("tenant_id", "user_id", "asset_id", name=op.f("pk_favorites")),
    )
    op.create_table(
        "shares",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("created_by", sa.Uuid(), nullable=False),
        sa.Column("target_type", sa.String(length=16), nullable=False),
        sa.Column("asset_id", sa.Uuid(), nullable=True),
        sa.Column("collection_id", sa.Uuid(), nullable=True),
        sa.Column("event_id", sa.Uuid(), nullable=True),
        sa.Column("token_hash", sa.LargeBinary(length=32), nullable=False),
        sa.Column("password_hash", sa.String(length=255), nullable=True),
        sa.Column("allow_download", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_by", sa.Uuid(), nullable=True),
        sa.Column("last_opened_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("open_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            TARGET_CHECK,
            name=op.f("ck_shares_target"),
        ),
        sa.ForeignKeyConstraint(
            ["created_by"],
            ["users.id"],
            name=op.f("fk_shares_created_by_users"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["revoked_by"],
            ["users.id"],
            name=op.f("fk_shares_revoked_by_users"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "asset_id"],
            ["assets.tenant_id", "assets.id"],
            name=op.f("fk_shares_tenant_id_asset_id_assets"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "collection_id"],
            ["collections.tenant_id", "collections.id"],
            name=op.f("fk_shares_tenant_id_collection_id_collections"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "event_id"],
            ["events.tenant_id", "events.id"],
            name=op.f("fk_shares_tenant_id_event_id_events"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["organizations.id"],
            name=op.f("fk_shares_tenant_id_organizations"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_shares")),
        sa.UniqueConstraint("token_hash", name=op.f("uq_shares_token_hash")),
    )
    op.create_index(
        "ix_shares_tenant_id_created_by", "shares", ["tenant_id", "created_by"], unique=False
    )
    op.add_column("assets", sa.Column("caption", sa.Text(), nullable=True))
    op.add_column("assets", sa.Column("caption_by", sa.Uuid(), nullable=True))
    op.add_column("assets", sa.Column("caption_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("assets", sa.Column("revision", sa.Integer(), server_default="1", nullable=False))
    op.create_foreign_key(
        op.f("fk_assets_caption_by_users"),
        "assets",
        "users",
        ["caption_by"],
        ["id"],
        ondelete="SET NULL",
    )
    for statement in RLS_STATEMENTS + JOB_FUNCTIONS:
        op.execute(statement)
    op.execute(DOCUMENT_REFRESH)
    op.execute("DROP TRIGGER search_document_asset ON assets")
    op.execute(ASSET_TRIGGER.format(columns=", caption"))


def downgrade() -> None:
    """Revert this revision."""
    op.execute("DROP TRIGGER search_document_asset ON assets")
    op.execute(ASSET_TRIGGER.format(columns=""))
    op.execute(PREVIOUS_DOCUMENT_REFRESH)
    op.drop_constraint(op.f("fk_assets_caption_by_users"), "assets", type_="foreignkey")
    op.drop_column("assets", "revision")
    op.drop_column("assets", "caption_at")
    op.drop_column("assets", "caption_by")
    op.drop_column("assets", "caption")
    op.drop_index("ix_shares_tenant_id_created_by", table_name="shares")
    op.drop_table("shares")
    op.drop_table("favorites")
    op.drop_index("ix_event_assets_tenant_id_asset_id", table_name="event_assets")
    op.drop_table("event_assets")
    op.drop_index("ix_collection_assets_tenant_id_asset_id", table_name="collection_assets")
    op.drop_table("collection_assets")
    op.drop_index("ix_asset_people_tenant_id_person_id", table_name="asset_people")
    op.drop_table("asset_people")
    op.drop_index(op.f("ix_collection_grants_group_id"), table_name="collection_grants")
    op.drop_table("collection_grants")
    op.drop_index(
        "ix_people_tenant_id_directory_ref",
        table_name="people",
        postgresql_where=sa.text("directory_ref IS NOT NULL"),
    )
    op.drop_table("people")
    op.drop_table("org_policies")
    op.drop_index("ix_events_tenant_id_status_starts_at", table_name="events")
    op.drop_table("events")
    op.drop_table("collections")
    for function in ("app_share_token_hash()", "job_overview()", "recent_failed_jobs(integer)"):
        op.execute(f"DROP FUNCTION {function}")
    op.execute("SELECT search_document_refresh(tenant_id, id) FROM assets")
