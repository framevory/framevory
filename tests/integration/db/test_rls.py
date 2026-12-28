import hashlib
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import pytest
import pytest_asyncio
from sqlalchemy import Executable, delete, insert, select, text, update
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from framevory.ai.models import AiConnection, AiInstancePolicy, AiTaskChoice
from framevory.audit.models import AuditEvent
from framevory.auth.models import User
from framevory.common.ids import uuid7
from framevory.connectors.models import ConnectorApp
from framevory.db.context import allow_invitation_lookup, set_request_context
from framevory.orgs.models import Group, Invitation, Membership, Organization
from framevory.search.models import StoredSearchSettings
from framevory.updates.models import LatestRelease, StoredUpdateSettings, UpdateRun


@dataclass(frozen=True)
class Tenant:
    """Identifiers of one seeded organization."""

    org_id: UUID
    user_id: UUID
    group_id: UUID
    invitation_hash: bytes


async def _seed_tenant(engine: AsyncEngine, name: str) -> Tenant:
    """Create an organization with one admin, one group and one invitation."""
    tenant = Tenant(uuid7(), uuid7(), uuid7(), hashlib.sha256(name.encode()).digest())
    async with engine.begin() as connection:
        await connection.execute(
            insert(User).values(
                id=tenant.user_id,
                email=f"{name}@example.com",
                display_name=name,
                status="active",
                is_instance_admin=False,
            )
        )
        await connection.execute(
            insert(Organization).values(id=tenant.org_id, name=name, slug=name)
        )
        await connection.execute(
            insert(Membership).values(tenant_id=tenant.org_id, user_id=tenant.user_id, role="admin")
        )
        await connection.execute(
            insert(Group).values(id=tenant.group_id, tenant_id=tenant.org_id, name="team")
        )
        await connection.execute(
            insert(Invitation).values(
                tenant_id=tenant.org_id,
                email=f"guest-{name}@example.com",
                role="viewer",
                token_hash=tenant.invitation_hash,
                expires_at=datetime.now(UTC) + timedelta(days=1),
            )
        )
    return tenant


@pytest_asyncio.fixture
async def tenants(owner_engine: AsyncEngine) -> tuple[Tenant, Tenant]:
    """Seed two isolated tenants."""
    return await _seed_tenant(owner_engine, "alpha"), await _seed_tenant(owner_engine, "beta")


async def _ids(engine: AsyncEngine, column: Any, **context: Any) -> set[UUID]:
    """Return the ids the application role can read under a request context."""
    async with AsyncSession(engine) as session, session.begin():
        await set_request_context(session, **context)
        return set((await session.execute(select(column))).scalars())


async def _write_as(engine: AsyncEngine, statement: Executable, **context: Any) -> None:
    """Execute one write under a request context and commit it."""
    async with AsyncSession(engine) as session, session.begin():
        await set_request_context(session, **context)
        await session.execute(statement)


async def test_tenant_context_limits_groups(
    app_engine: AsyncEngine, tenants: tuple[Tenant, Tenant]
) -> None:
    """A tenant context exposes only that tenant's groups."""
    alpha, beta = tenants
    visible = await _ids(app_engine, Group.id, user_id=alpha.user_id, tenant_id=alpha.org_id)
    assert visible == {alpha.group_id}
    assert beta.group_id not in visible


async def test_missing_context_exposes_nothing(
    app_engine: AsyncEngine, tenants: tuple[Tenant, Tenant]
) -> None:
    """Without a request context no tenant data is readable."""
    assert await _ids(app_engine, Organization.id) == set()
    assert await _ids(app_engine, Group.id) == set()
    assert await _ids(app_engine, Membership.tenant_id) == set()
    assert await _ids(app_engine, Invitation.id) == set()


async def test_user_sees_only_own_organizations(
    app_engine: AsyncEngine, tenants: tuple[Tenant, Tenant]
) -> None:
    """Without a tenant, a user sees the organizations they belong to."""
    alpha, _ = tenants
    assert await _ids(app_engine, Organization.id, user_id=alpha.user_id) == {alpha.org_id}
    assert await _ids(app_engine, Membership.tenant_id, user_id=alpha.user_id) == {alpha.org_id}


async def test_instance_admin_has_no_implicit_content_access(
    app_engine: AsyncEngine, tenants: tuple[Tenant, Tenant]
) -> None:
    """Instance admins list organizations but cannot read their content."""
    alpha, beta = tenants
    assert await _ids(app_engine, Organization.id, instance_admin=True) == {
        alpha.org_id,
        beta.org_id,
    }
    assert await _ids(app_engine, Group.id, instance_admin=True) == set()
    assert await _ids(app_engine, Membership.tenant_id, instance_admin=True) == set()


async def test_cross_tenant_write_is_rejected(
    app_engine: AsyncEngine, tenants: tuple[Tenant, Tenant]
) -> None:
    """Rows cannot be written into another tenant."""
    alpha, beta = tenants
    intrusion = insert(Group).values(tenant_id=beta.org_id, name="intruders")
    with pytest.raises(DBAPIError, match="row-level security"):
        await _write_as(app_engine, intrusion, user_id=alpha.user_id, tenant_id=alpha.org_id)


async def test_invitation_lookup_by_token_hash(
    app_engine: AsyncEngine, tenants: tuple[Tenant, Tenant]
) -> None:
    """A token hash unlocks exactly its own invitation."""
    alpha, _ = tenants
    async with AsyncSession(app_engine) as session, session.begin():
        await allow_invitation_lookup(session, alpha.invitation_hash)
        tenants_found = set((await session.execute(select(Invitation.tenant_id))).scalars())
    assert tenants_found == {alpha.org_id}


async def test_audit_events_are_tenant_scoped(
    app_engine: AsyncEngine, tenants: tuple[Tenant, Tenant]
) -> None:
    """Audit writes respect the tenant and instance events stay with instance admins."""
    alpha, beta = tenants
    async with AsyncSession(app_engine) as session, session.begin():
        await set_request_context(session, user_id=alpha.user_id, tenant_id=alpha.org_id)
        await session.execute(
            insert(AuditEvent).values(tenant_id=alpha.org_id, action="test", result="success")
        )
        await session.execute(
            insert(AuditEvent).values(tenant_id=None, action="login", result="failure")
        )
    foreign_event = insert(AuditEvent).values(tenant_id=beta.org_id, action="x", result="success")
    with pytest.raises(DBAPIError, match="row-level security"):
        await _write_as(app_engine, foreign_event, user_id=alpha.user_id, tenant_id=alpha.org_id)
    tenant_view = await _ids(app_engine, AuditEvent.tenant_id, tenant_id=alpha.org_id)
    admin_view = await _ids(app_engine, AuditEvent.tenant_id, instance_admin=True)
    assert tenant_view == {alpha.org_id}
    assert admin_view == {None}


async def test_only_instance_admins_write_connector_apps(
    app_engine: AsyncEngine, tenants: tuple[Tenant, Tenant]
) -> None:
    """Every request can use a provider app and only an instance admin can enter one."""
    alpha, _ = tenants
    entered = insert(ConnectorApp).values(
        provider="google_drive", client_id="client", client_secret=b"sealed"
    )
    with pytest.raises(DBAPIError, match="row-level security"):
        await _write_as(app_engine, entered, user_id=alpha.user_id, tenant_id=alpha.org_id)
    await _write_as(app_engine, entered, instance_admin=True)
    visible = await _ids(app_engine, ConnectorApp.client_id, tenant_id=alpha.org_id)
    assert visible == {"client"}
    changed = update(ConnectorApp).values(client_id="taken")
    await _write_as(app_engine, changed, user_id=alpha.user_id, tenant_id=alpha.org_id)
    assert await _ids(app_engine, ConnectorApp.client_id) == {"client"}


async def test_only_instance_admins_write_ai_settings(
    app_engine: AsyncEngine, tenants: tuple[Tenant, Tenant]
) -> None:
    """Every request can use the AI settings and only an instance admin can change them."""
    alpha, _ = tenants
    entered = [
        insert(AiConnection).values(id="openai", provider="openai", credentials=b"sealed"),
        insert(AiTaskChoice).values(task="vision", connection_id="openai", model="model"),
        insert(AiInstancePolicy).values(
            id=1, mode="external", allow_org_overrides=False, org_providers=[], org_endpoints=[]
        ),
    ]
    for statement in entered:
        with pytest.raises(DBAPIError, match="row-level security"):
            await _write_as(app_engine, statement, user_id=alpha.user_id, tenant_id=alpha.org_id)
        await _write_as(app_engine, statement, instance_admin=True)
    assert await _ids(app_engine, AiConnection.id, tenant_id=alpha.org_id) == {"openai"}
    for table in (AiConnection, AiTaskChoice, AiInstancePolicy):
        await _write_as(app_engine, delete(table), user_id=alpha.user_id, tenant_id=alpha.org_id)
    assert await _ids(app_engine, AiConnection.id) == {"openai"}
    assert await _ids(app_engine, AiTaskChoice.model) == {"model"}
    assert await _ids(app_engine, AiInstancePolicy.mode) == {"external"}


async def test_only_instance_admins_write_search_settings(
    app_engine: AsyncEngine, tenants: tuple[Tenant, Tenant]
) -> None:
    """Every request can read the search method and only an instance admin can change it."""
    alpha, _ = tenants
    entered = insert(StoredSearchSettings).values(id=1, method="ai", compared_files=30)
    with pytest.raises(DBAPIError, match="row-level security"):
        await _write_as(app_engine, entered, user_id=alpha.user_id, tenant_id=alpha.org_id)
    await _write_as(app_engine, entered, instance_admin=True)
    method = StoredSearchSettings.method
    assert await _ids(app_engine, method, tenant_id=alpha.org_id) == {"ai"}
    changed = update(StoredSearchSettings).values(method="embeddings")
    await _write_as(app_engine, changed, user_id=alpha.user_id, tenant_id=alpha.org_id)
    assert await _ids(app_engine, method) == {"ai"}


async def test_members_cannot_touch_updates(
    app_engine: AsyncEngine, tenants: tuple[Tenant, Tenant]
) -> None:
    """Only an instance admin and the worker read and write the updates of the server."""
    alpha, _ = tenants
    member = {"user_id": alpha.user_id, "tenant_id": alpha.org_id}
    settings = insert(StoredUpdateSettings).values(
        id=1, check_enabled=True, automatic=True, hour=3, time_zone="UTC"
    )
    release = insert(LatestRelease).values(id=1, checked_at=datetime.now(UTC), version="9.0.0")
    run = insert(UpdateRun).values(
        trigger="button", from_version="1.0.0", to_version="9.0.0", state="requested"
    )
    for statement in (settings, release, run):
        with pytest.raises(DBAPIError, match="row-level security"):
            await _write_as(app_engine, statement, **member)
    with pytest.raises(DBAPIError, match="row-level security"):
        await _write_as(app_engine, release, instance_admin=True)
    for statement in (settings, run):
        await _write_as(app_engine, statement, instance_admin=True)
    assert await _ids(app_engine, UpdateRun.to_version, tenant_id=alpha.org_id) == set()
    assert await _ids(app_engine, UpdateRun.to_version, instance_admin=True) == {"9.0.0"}


async def test_reads_use_transaction_local_context(
    app_engine: AsyncEngine, tenants: tuple[Tenant, Tenant]
) -> None:
    """Context does not leak to the next transaction on a pooled connection."""
    alpha, _ = tenants
    async with app_engine.connect() as connection:
        async with connection.begin():
            await connection.execute(
                text("SELECT set_config('app.tenant_id', :tenant, true)"),
                {"tenant": str(alpha.org_id)},
            )
        async with connection.begin():
            leaked = (await connection.execute(select(Group.id))).scalars().all()
    assert leaked == []
