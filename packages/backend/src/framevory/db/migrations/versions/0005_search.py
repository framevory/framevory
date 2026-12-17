"""Search: full-text documents, the active embedding profile and assistant conversations.

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-09 09:00:00.000000
"""

from collections.abc import Sequence
from datetime import datetime

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0005"
down_revision: str | None = "0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

FUNCTIONS = [
    """CREATE FUNCTION search_document_refresh(p_tenant uuid, p_asset uuid) RETURNS void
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
       $$""",
    """CREATE FUNCTION search_document_asset_changed() RETURNS trigger
       LANGUAGE plpgsql SET search_path = public, pg_temp AS $$
       BEGIN
           PERFORM search_document_refresh(NEW.tenant_id, NEW.id);
           RETURN NULL;
       END $$""",
    """CREATE FUNCTION search_document_description_changed() RETURNS trigger
       LANGUAGE plpgsql SET search_path = public, pg_temp AS $$
       BEGIN
           IF TG_OP = 'DELETE' THEN
               PERFORM search_document_refresh(OLD.tenant_id, OLD.asset_id);
           ELSE
               PERFORM search_document_refresh(NEW.tenant_id, NEW.asset_id);
           END IF;
           RETURN NULL;
       END $$""",
    """CREATE FUNCTION purge_assistant_conversations(p_before timestamptz) RETURNS integer
       LANGUAGE sql SECURITY DEFINER SET search_path = public, pg_temp AS $$
       WITH removed AS (
           DELETE FROM assistant_conversations WHERE updated_at < p_before RETURNING 1
       ) SELECT count(*)::integer FROM removed
       $$""",
]

TRIGGERS = [
    """CREATE TRIGGER search_document_asset AFTER INSERT OR UPDATE OF name, external_id, source_id
       ON assets FOR EACH ROW EXECUTE FUNCTION search_document_asset_changed()""",
    """CREATE TRIGGER search_document_description AFTER INSERT OR UPDATE OF text OR DELETE
       ON descriptions FOR EACH ROW EXECUTE FUNCTION search_document_description_changed()""",
]

RLS_STATEMENTS = [
    "ALTER TABLE search_documents ENABLE ROW LEVEL SECURITY",
    """CREATE POLICY search_documents_tenant ON search_documents
       USING (tenant_id = app_tenant_id()) WITH CHECK (tenant_id = app_tenant_id())""",
    *[
        statement
        for table in ("assistant_conversations", "assistant_messages")
        for statement in (
            f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY",
            f"""CREATE POLICY {table}_owner ON {table}
                USING (tenant_id = app_tenant_id() AND user_id = app_user_id())
                WITH CHECK (tenant_id = app_tenant_id() AND user_id = app_user_id())""",
        )
    ],
]


def _timestamp(name: str) -> sa.Column[datetime]:
    """Return a timestamp column that defaults to the current time."""
    return sa.Column(
        name, sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
    )


def upgrade() -> None:
    """Apply this revision."""
    op.add_column(
        "embedding_profiles",
        sa.Column("active", sa.Boolean(), server_default=sa.false(), nullable=False),
    )
    op.create_index(
        "ix_embedding_profiles_active",
        "embedding_profiles",
        ["active"],
        unique=True,
        postgresql_where=sa.text("active"),
    )
    op.execute(
        "UPDATE embedding_profiles SET active = true"
        " WHERE (SELECT count(*) FROM embedding_profiles) = 1"
    )
    op.create_table(
        "search_documents",
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("asset_id", sa.Uuid(), nullable=False),
        sa.Column("name", postgresql.TSVECTOR(), nullable=False),
        sa.Column("folder", postgresql.TSVECTOR(), nullable=False),
        sa.Column("content", postgresql.TSVECTOR(), nullable=False),
        sa.Column("document", postgresql.TSVECTOR(), nullable=False),
        _timestamp("updated_at"),
        sa.ForeignKeyConstraint(
            ["tenant_id", "asset_id"],
            ["assets.tenant_id", "assets.id"],
            name=op.f("fk_search_documents_tenant_id_asset_id_assets"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["organizations.id"],
            name=op.f("fk_search_documents_tenant_id_organizations"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("tenant_id", "asset_id", name=op.f("pk_search_documents")),
    )
    op.create_index(
        "ix_search_documents_document",
        "search_documents",
        ["document"],
        postgresql_using="gin",
    )
    op.create_table(
        "assistant_conversations",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        _timestamp("created_at"),
        _timestamp("updated_at"),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["organizations.id"],
            name=op.f("fk_assistant_conversations_tenant_id_organizations"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_assistant_conversations_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_assistant_conversations")),
    )
    op.create_index(
        "ix_assistant_conversations_tenant_id_user_id_updated_at",
        "assistant_conversations",
        ["tenant_id", "user_id", "updated_at"],
    )
    op.create_table(
        "assistant_messages",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("conversation_id", sa.Uuid(), nullable=False),
        sa.Column("role", sa.String(length=16), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column(
            "tool_calls",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column("tool_call_id", sa.String(length=200), nullable=True),
        sa.Column(
            "asset_ids",
            postgresql.ARRAY(sa.Uuid()),
            server_default=sa.text("'{}'::uuid[]"),
            nullable=False,
        ),
        _timestamp("created_at"),
        sa.CheckConstraint(
            "role IN ('user', 'assistant', 'tool')", name=op.f("ck_assistant_messages_role")
        ),
        sa.ForeignKeyConstraint(
            ["conversation_id"],
            ["assistant_conversations.id"],
            name=op.f("fk_assistant_messages_conversation_id_assistant_conversations"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["organizations.id"],
            name=op.f("fk_assistant_messages_tenant_id_organizations"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_assistant_messages_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_assistant_messages")),
    )
    op.create_index(
        "ix_assistant_messages_conversation_id_created_at",
        "assistant_messages",
        ["conversation_id", "created_at"],
    )
    for statement in FUNCTIONS + TRIGGERS + RLS_STATEMENTS:
        op.execute(statement)
    op.execute("SELECT search_document_refresh(tenant_id, id) FROM assets")


def downgrade() -> None:
    """Revert this revision."""
    op.execute("DROP TRIGGER search_document_description ON descriptions")
    op.execute("DROP TRIGGER search_document_asset ON assets")
    op.drop_index("ix_assistant_messages_conversation_id_created_at", "assistant_messages")
    op.drop_table("assistant_messages")
    op.drop_index(
        "ix_assistant_conversations_tenant_id_user_id_updated_at", "assistant_conversations"
    )
    op.drop_table("assistant_conversations")
    op.drop_index("ix_search_documents_document", "search_documents")
    op.drop_table("search_documents")
    for function in (
        "purge_assistant_conversations(timestamptz)",
        "search_document_description_changed()",
        "search_document_asset_changed()",
        "search_document_refresh(uuid, uuid)",
    ):
        op.execute(f"DROP FUNCTION {function}")
    op.drop_index("ix_embedding_profiles_active", "embedding_profiles")
    op.drop_column("embedding_profiles", "active")
