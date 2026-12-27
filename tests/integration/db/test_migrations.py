import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import Connection, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncEngine

from framevory.config.schema import FramevoryConfig
from framevory.config.secrets import SecretResolver
from framevory.db.migrate import alembic_config, upgrade_database
from framevory.db.models import Base


def _schema_differences(connection: Connection) -> list[object]:
    """Compare the live schema with the ORM metadata."""
    return list(compare_metadata(MigrationContext.configure(connection), Base.metadata))


async def test_upgrade_is_idempotent(
    config: FramevoryConfig, secrets: SecretResolver, migrated: None
) -> None:
    """A second upgrade succeeds and changes nothing."""
    await upgrade_database(config.database, secrets)


async def test_models_match_migrated_schema(owner_engine: AsyncEngine) -> None:
    """Migrations produce exactly the schema the models describe."""
    async with owner_engine.connect() as connection:
        differences = await connection.run_sync(_schema_differences)
    assert differences == []


async def test_search_revision_rolls_back_and_applies_again(
    config: FramevoryConfig, secrets: SecretResolver, owner_engine: AsyncEngine
) -> None:
    """Revision 0005 removes its tables and functions, then applies again cleanly."""
    async with owner_engine.begin() as connection:
        await connection.run_sync(lambda sync: command.downgrade(alembic_config(sync), "0004"))
        tables = set(
            await connection.scalars(
                text("SELECT tablename FROM pg_tables WHERE schemaname = 'public'")
            )
        )
        functions = set(
            await connection.scalars(
                text("SELECT proname FROM pg_proc WHERE proname LIKE 'search_document%'")
            )
        )
        active = await connection.scalar(
            text(
                "SELECT count(*) FROM information_schema.columns"
                " WHERE table_name = 'embedding_profiles' AND column_name = 'active'"
            )
        )
    assert not tables & {"search_documents", "assistant_conversations", "assistant_messages"}
    assert (functions, active) == (set(), 0)
    await upgrade_database(config.database, secrets)
    async with owner_engine.connect() as connection:
        assert await connection.run_sync(_schema_differences) == []
        version = await connection.scalar(text("SELECT version_num FROM alembic_version"))
    assert version == "0018"


async def test_dashboard_revision_rolls_back_and_applies_again(
    config: FramevoryConfig, secrets: SecretResolver, owner_engine: AsyncEngine
) -> None:
    """Revision 0006 removes its tables, columns and functions, then applies again cleanly."""
    async with owner_engine.begin() as connection:
        await connection.run_sync(lambda sync: command.downgrade(alembic_config(sync), "0005"))
        tables = set(
            await connection.scalars(
                text("SELECT tablename FROM pg_tables WHERE schemaname = 'public'")
            )
        )
        functions = set(
            await connection.scalars(
                text(
                    "SELECT proname FROM pg_proc WHERE proname IN"
                    " ('app_share_token_hash', 'job_overview', 'recent_failed_jobs')"
                )
            )
        )
        captions = await connection.scalar(
            text(
                "SELECT count(*) FROM information_schema.columns"
                " WHERE table_name = 'assets' AND column_name IN ('caption', 'revision')"
            )
        )
    assert not tables & {"collections", "events", "people", "shares", "favorites", "org_policies"}
    assert (functions, captions) == (set(), 0)
    await upgrade_database(config.database, secrets)
    async with owner_engine.connect() as connection:
        assert await connection.run_sync(_schema_differences) == []
        version = await connection.scalar(text("SELECT version_num FROM alembic_version"))
    assert version == "0018"


async def test_video_revision_rolls_back_and_applies_again(
    config: FramevoryConfig, secrets: SecretResolver, owner_engine: AsyncEngine
) -> None:
    """Revision 0007 removes its tables and the duration column, then applies again cleanly."""
    async with owner_engine.begin() as connection:
        await connection.run_sync(lambda sync: command.downgrade(alembic_config(sync), "0006"))
        tables = set(
            await connection.scalars(
                text("SELECT tablename FROM pg_tables WHERE schemaname = 'public'")
            )
        )
        durations = await connection.scalar(
            text(
                "SELECT count(*) FROM information_schema.columns"
                " WHERE table_name = 'assets' AND column_name = 'duration_ms'"
            )
        )
    assert not tables & {"videos", "video_segments", "segment_embeddings"}
    assert durations == 0
    await upgrade_database(config.database, secrets)
    async with owner_engine.connect() as connection:
        assert await connection.run_sync(_schema_differences) == []


async def test_cloud_source_revision_rolls_back_and_applies_again(
    config: FramevoryConfig, secrets: SecretResolver, owner_engine: AsyncEngine
) -> None:
    """Revision 0008 removes its tables and source columns, then applies again cleanly."""
    async with owner_engine.begin() as connection:
        await connection.run_sync(lambda sync: command.downgrade(alembic_config(sync), "0007"))
        tables = set(
            await connection.scalars(
                text("SELECT tablename FROM pg_tables WHERE schemaname = 'public'")
            )
        )
        cursors = await connection.scalar(
            text(
                "SELECT count(*) FROM information_schema.columns"
                " WHERE table_name = 'sources' AND column_name = 'sync_cursor'"
            )
        )
    assert not tables & {"source_folders", "asset_principals", "group_principals"}
    assert cursors == 0
    await upgrade_database(config.database, secrets)
    async with owner_engine.connect() as connection:
        assert await connection.run_sync(_schema_differences) == []


async def test_quota_revision_rolls_back_and_applies_again(
    config: FramevoryConfig, secrets: SecretResolver, owner_engine: AsyncEngine
) -> None:
    """Revision 0009 removes its tables and functions, then applies again cleanly."""
    async with owner_engine.begin() as connection:
        await connection.run_sync(lambda sync: command.downgrade(alembic_config(sync), "0008"))
        tables = set(
            await connection.scalars(
                text("SELECT tablename FROM pg_tables WHERE schemaname = 'public'")
            )
        )
        functions = set(
            await connection.scalars(
                text(
                    "SELECT proname FROM pg_proc WHERE proname IN ('managed_bytes',"
                    " 'organization_usage', 'organization_ai_cost', 'record_storage_snapshots')"
                )
            )
        )
    assert not tables & {"organization_quotas", "usage_records"}
    assert functions == set()
    await upgrade_database(config.database, secrets)
    async with owner_engine.connect() as connection:
        assert await connection.run_sync(_schema_differences) == []


async def test_provisioning_revision_rolls_back_and_applies_again(
    config: FramevoryConfig, secrets: SecretResolver, owner_engine: AsyncEngine
) -> None:
    """Revision 0010 removes service tokens and suspension, then applies again cleanly."""
    async with owner_engine.begin() as connection:
        await connection.run_sync(lambda sync: command.downgrade(alembic_config(sync), "0009"))
        tables = set(
            await connection.scalars(
                text("SELECT tablename FROM pg_tables WHERE schemaname = 'public'")
            )
        )
        suspended = await connection.scalar(
            text(
                "SELECT count(*) FROM information_schema.columns"
                " WHERE table_name = 'organizations' AND column_name = 'suspended_at'"
            )
        )
        due = await connection.scalar(text("SELECT count(*) FROM due_source_refs('1 hour', 1)"))
    assert "service_tokens" not in tables
    assert (suspended, due) == (0, 0)
    await upgrade_database(config.database, secrets)
    async with owner_engine.connect() as connection:
        assert await connection.run_sync(_schema_differences) == []


async def test_export_revision_rolls_back_and_applies_again(
    config: FramevoryConfig, secrets: SecretResolver, owner_engine: AsyncEngine
) -> None:
    """Revision 0011 removes the export table and its function, then applies again cleanly."""
    async with owner_engine.begin() as connection:
        await connection.run_sync(lambda sync: command.downgrade(alembic_config(sync), "0010"))
        tables = set(
            await connection.scalars(
                text("SELECT tablename FROM pg_tables WHERE schemaname = 'public'")
            )
        )
        functions = await connection.scalar(
            text("SELECT count(*) FROM pg_proc WHERE proname = 'expired_export_refs'")
        )
    assert "organization_exports" not in tables
    assert functions == 0
    await upgrade_database(config.database, secrets)
    async with owner_engine.connect() as connection:
        assert await connection.run_sync(_schema_differences) == []


async def test_deletion_revision_rolls_back_and_applies_again(
    config: FramevoryConfig, secrets: SecretResolver, owner_engine: AsyncEngine
) -> None:
    """Revision 0012 removes the deletion mark and the purge function, then applies again."""
    async with owner_engine.begin() as connection:
        await connection.run_sync(lambda sync: command.downgrade(alembic_config(sync), "0011"))
        deleted = await connection.scalar(
            text(
                "SELECT count(*) FROM information_schema.columns"
                " WHERE table_name = 'organizations' AND column_name = 'deleted_at'"
            )
        )
        functions = await connection.scalar(
            text("SELECT count(*) FROM pg_proc WHERE proname = 'purge_organization'")
        )
    assert (deleted, functions) == (0, 0)
    await upgrade_database(config.database, secrets)
    async with owner_engine.connect() as connection:
        assert await connection.run_sync(_schema_differences) == []


async def test_metrics_revision_rolls_back_and_applies_again(
    config: FramevoryConfig, secrets: SecretResolver, owner_engine: AsyncEngine
) -> None:
    """Revision 0013 removes the metrics function, then applies again."""
    async with owner_engine.begin() as connection:
        await connection.run_sync(lambda sync: command.downgrade(alembic_config(sync), "0012"))
        functions = await connection.scalar(
            text("SELECT count(*) FROM pg_proc WHERE proname = 'instance_metrics'")
        )
    assert functions == 0
    await upgrade_database(config.database, secrets)
    async with owner_engine.connect() as connection:
        assert await connection.run_sync(_schema_differences) == []
        functions = await connection.scalar(
            text("SELECT count(*) FROM pg_proc WHERE proname = 'instance_metrics'")
        )
    assert functions == 1


async def test_connector_app_revision_rolls_back_and_applies_again(
    config: FramevoryConfig, secrets: SecretResolver, owner_engine: AsyncEngine
) -> None:
    """Revision 0014 removes the entered apps, then applies again."""
    async with owner_engine.begin() as connection:
        await connection.run_sync(lambda sync: command.downgrade(alembic_config(sync), "0013"))
        table = await connection.scalar(text("SELECT to_regclass('connector_apps')::text"))
    assert table is None
    await upgrade_database(config.database, secrets)
    async with owner_engine.connect() as connection:
        assert await connection.run_sync(_schema_differences) == []


async def test_upload_store_revision_rolls_back_and_applies_again(
    config: FramevoryConfig, secrets: SecretResolver, owner_engine: AsyncEngine
) -> None:
    """Revision 0015 removes the external upload storage, then applies again."""
    async with owner_engine.begin() as connection:
        await connection.run_sync(lambda sync: command.downgrade(alembic_config(sync), "0014"))
        table = await connection.scalar(text("SELECT to_regclass('upload_stores')::text"))
    assert table is None
    await upgrade_database(config.database, secrets)
    async with owner_engine.connect() as connection:
        assert await connection.run_sync(_schema_differences) == []


async def test_ai_settings_revision_rolls_back_and_applies_again(
    config: FramevoryConfig, secrets: SecretResolver, owner_engine: AsyncEngine
) -> None:
    """Revision 0016 removes the entered AI providers, then applies again."""
    async with owner_engine.begin() as connection:
        await connection.run_sync(lambda sync: command.downgrade(alembic_config(sync), "0015"))
        table = await connection.scalar(text("SELECT to_regclass('ai_connections')::text"))
    assert table is None
    await upgrade_database(config.database, secrets)
    async with owner_engine.connect() as connection:
        assert await connection.run_sync(_schema_differences) == []


async def test_search_settings_revision_rolls_back_and_applies_again(
    config: FramevoryConfig, secrets: SecretResolver, owner_engine: AsyncEngine
) -> None:
    """Revision 0017 removes the search method and the size function, then applies again."""
    async with owner_engine.begin() as connection:
        await connection.run_sync(lambda sync: command.downgrade(alembic_config(sync), "0016"))
        table = await connection.scalar(text("SELECT to_regclass('search_settings')::text"))
        function = await connection.scalar(text("SELECT to_regproc('largest_library')::text"))
    assert (table, function) == (None, None)
    await upgrade_database(config.database, secrets)
    async with owner_engine.connect() as connection:
        assert await connection.run_sync(_schema_differences) == []


async def test_collection_color_revision_colors_existing_collections(
    config: FramevoryConfig, secrets: SecretResolver, owner_engine: AsyncEngine
) -> None:
    """Revision 0018 gives the collections of each organization the colors in turn."""
    async with owner_engine.begin() as connection:
        await connection.run_sync(lambda sync: command.downgrade(alembic_config(sync), "0017"))
        for slug, count in (("colors-a", 7), ("colors-b", 1)):
            await connection.execute(
                text(
                    "WITH org AS (INSERT INTO organizations (id, slug, name)"
                    " VALUES (gen_random_uuid(), :slug, :slug) RETURNING id)"
                    " INSERT INTO collections (id, tenant_id, name, created_at)"
                    " SELECT gen_random_uuid(), org.id, 'c' || n, now() + n * interval '1 second'"
                    " FROM org, generate_series(1, CAST(:count AS integer)) n"
                ),
                {"slug": slug, "count": count},
            )
    await upgrade_database(config.database, secrets)
    async with owner_engine.begin() as connection:
        assert await connection.run_sync(_schema_differences) == []
        rows = await connection.execute(
            text(
                "SELECT o.slug, c.name, c.color FROM collections c"
                " JOIN organizations o ON o.id = c.tenant_id"
                " WHERE o.slug IN ('colors-a', 'colors-b') ORDER BY o.slug, c.name"
            )
        )
        colors = [tuple(row) for row in rows]
        await connection.execute(
            text("DELETE FROM organizations WHERE slug IN ('colors-a', 'colors-b')")
        )
    expected = ["blue", "clay", "teal", "violet", "pink", "sand", "blue"]
    assert colors == [
        *(("colors-a", f"c{number}", color) for number, color in enumerate(expected, 1)),
        ("colors-b", "c1", "blue"),
    ]


async def test_every_tenant_table_has_row_level_security(owner_engine: AsyncEngine) -> None:
    """Each table with an organization column filters its rows by organization."""
    async with owner_engine.connect() as connection:
        rows = await connection.execute(
            text(
                "SELECT c.relname FROM pg_class c"
                " JOIN pg_namespace n ON n.oid = c.relnamespace"
                " JOIN pg_attribute a ON a.attrelid = c.oid AND a.attname = 'tenant_id'"
                " WHERE n.nspname = 'public' AND c.relkind = 'r' AND NOT c.relrowsecurity"
            )
        )
        unprotected = sorted(row[0] for row in rows)
    assert unprotected == []


async def test_application_role_cannot_bypass_security(app_engine: AsyncEngine) -> None:
    """The application role is not a superuser and cannot bypass row-level security."""
    async with app_engine.connect() as connection:
        row = (
            await connection.execute(
                text(
                    "SELECT rolsuper, rolbypassrls, rolcreaterole, rolcreatedb"
                    " FROM pg_roles WHERE rolname = current_user"
                )
            )
        ).one()
    assert tuple(row) == (False, False, False, False)


@pytest.mark.parametrize(
    "statement",
    [
        "DELETE FROM audit_events",
        "UPDATE audit_events SET action = 'x'",
        "DELETE FROM usage_events",
        "UPDATE usage_events SET input_tokens = 0",
        "DELETE FROM usage_records",
        "UPDATE usage_records SET quantity = 0",
    ],
)
async def test_audit_events_are_append_only(app_engine: AsyncEngine, statement: str) -> None:
    """The application role cannot rewrite the audit trail or usage history."""
    async with app_engine.connect() as connection:
        with pytest.raises(DBAPIError, match="permission denied"):
            await connection.execute(text(statement))


async def test_application_role_cannot_create_tables(app_engine: AsyncEngine) -> None:
    """Schema changes are reserved for the owner role."""
    async with app_engine.connect() as connection:
        with pytest.raises(DBAPIError, match="permission denied"):
            await connection.execute(text("CREATE TABLE intruder (id int)"))
