from datetime import timedelta
from typing import Any, cast
from uuid import UUID

from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import text, update
from sqlalchemy.ext.asyncio import AsyncEngine

from framevory.common.clock import utcnow
from framevory.db.context import set_worker_context
from framevory.jobs.models import Job, JobState
from framevory.jobs.service import JobRequest
from framevory.provisioning.models import TokenScope
from framevory.provisioning.service import PURGE_KIND
from framevory_api.services import Services
from integration.support import ClientFactory, MakeUser, create_org, run_jobs, sign_in, upload_file
from media_files import jpeg, picture

PATH = "provisioning/organizations/alpha"
PHOTO = jpeg(picture())
SHARE_PASSWORD = "harbour-lights"
TENANT_TABLES = (
    "assets",
    "audit_events",
    "usage_records",
    "organization_exports",
    "shares",
    "jobs",
)


def _services(app: FastAPI) -> Services:
    """Return the services of a running test application."""
    return cast("Services", app.state.services)


async def _setup(
    app: FastAPI, clients: ClientFactory, make_user: MakeUser
) -> tuple[AsyncClient, str, AsyncClient]:
    """Return the admin of alpha, its id and a control plane client with a provisioning token."""
    await make_user("alice@example.com", admin=True)
    alice = clients()
    await sign_in(alice, "alice@example.com")
    alpha = await create_org(alice, "alpha")
    services = _services(app)
    async with services.session_factory() as db, db.begin():
        issued = await services.service_tokens.create(db, "billing", [TokenScope.PROVISIONING])
    control = clients()
    control.headers["Authorization"] = f"Bearer {issued.secret}"
    return alice, alpha, control


async def _remaining_rows(engine: AsyncEngine, tenant_id: str) -> dict[str, int]:
    """Count the rows that still belong to an organization, past row-level security."""
    async with engine.connect() as connection:
        counts = {
            table: await connection.scalar(
                text(f"SELECT count(*) FROM {table} WHERE tenant_id = :tenant"),  # noqa: S608
                {"tenant": tenant_id},
            )
            for table in TENANT_TABLES
        }
        counts["organizations"] = await connection.scalar(
            text("SELECT count(*) FROM organizations WHERE id = :tenant"), {"tenant": tenant_id}
        )
    return cast("dict[str, int]", counts)


async def test_deleting_an_organization_removes_its_data(
    storage_app: FastAPI,
    storage_client: ClientFactory,
    make_user: MakeUser,
    owner_engine: AsyncEngine,
) -> None:
    """A confirmed deletion of a suspended organization ends access, then purges files and rows."""
    alice, alpha, control = await _setup(storage_app, storage_client, make_user)
    await upload_file(alice, alpha, "fair.jpg", PHOTO)
    await run_jobs(storage_app)
    (asset,) = (await alice.get(f"orgs/{alpha}/assets")).json()["items"]
    share = await alice.post(
        f"orgs/{alpha}/shares",
        json={
            "target_type": "asset",
            "target_id": asset["id"],
            "expires_in_days": 7,
            "password": SHARE_PASSWORD,
        },
    )
    assert share.status_code == 201, share.text
    assert (await alice.post(f"orgs/{alpha}/exports")).status_code == 202
    await run_jobs(storage_app)
    before = await _remaining_rows(owner_engine, alpha)
    assert before["assets"] == before["organization_exports"] == before["shares"] == 1

    early = await control.delete(PATH, params={"confirm": "alpha"})
    assert (early.status_code, early.json()["code"]) == (409, "organization_not_suspended")
    assert (await control.post(f"{PATH}/suspend")).status_code == 200
    wrong = await control.delete(PATH, params={"confirm": "beta"})
    assert (wrong.status_code, wrong.json()["code"]) == (422, "confirmation_mismatch")
    deleted = await control.delete(PATH, params={"confirm": "alpha"})
    assert deleted.status_code == 202, deleted.text
    assert deleted.json()["deleted_at"] is not None
    assert (await control.delete(PATH, params={"confirm": "alpha"})).status_code == 202
    assert (await control.get(PATH)).json()["organization"]["deleted_at"] is not None
    for refused in (
        await control.put(PATH, json={"name": "Alpha", "owner_email": "owner@example.com"}),
        await control.post(f"{PATH}/resume"),
        await control.post(f"{PATH}/exports"),
    ):
        assert (refused.status_code, refused.json()["code"]) == (409, "organization_deleting")
    assert (await alice.get("orgs")).json() == []
    assert (await alice.get(f"orgs/{alpha}/assets")).status_code == 404
    token = str(share.json()["url"]).split("/s#", 1)[1]
    opened = await storage_client().post(
        "public/shares/session", json={"token": token, "password": SHARE_PASSWORD}
    )
    assert opened.status_code == 404

    await run_jobs(storage_app)
    services = _services(storage_app)
    prefix = services.managed.tenant_prefix(UUID(alpha))
    assert [key async for key, _, _, _ in services.managed.bucket.iter_keys(prefix)] == []
    assert set((await _remaining_rows(owner_engine, alpha)).values()) == {0}
    assert (await control.get(PATH)).status_code == 404
    actions = [event["action"] for event in (await alice.get("admin/audit")).json()["items"]]
    assert {"provisioning.organization.delete", "organization.purge"} <= set(actions)
    again = await control.put(PATH, json={"name": "Alpha", "owner_email": "owner@example.com"})
    assert (again.status_code, again.json()["created"]) == (201, True)


async def test_purge_waits_for_running_jobs(
    storage_app: FastAPI, storage_client: ClientFactory, make_user: MakeUser
) -> None:
    """A job that still holds its lease delays the purge; the purge cancels it and retries."""
    _, alpha, control = await _setup(storage_app, storage_client, make_user)
    services = _services(storage_app)
    tenant_id = UUID(alpha)
    async with services.session_factory() as db, db.begin():
        await set_worker_context(db, tenant_id)
        await services.jobs.enqueue(
            db,
            JobRequest(
                kind="asset.index", queue="media_cpu", idempotency_key="busy", tenant_id=tenant_id
            ),
        )
        await db.execute(
            update(Job)
            .where(Job.idempotency_key == "busy")
            .values(state=JobState.RUNNING, lease_until=utcnow() + timedelta(minutes=5))
        )
    assert (await control.post(f"{PATH}/suspend")).status_code == 200
    assert (await control.delete(PATH, params={"confirm": "alpha"})).status_code == 202
    await run_jobs(storage_app)
    assert (await control.get(PATH)).status_code == 200
    async with services.session_factory() as db, db.begin():
        await set_worker_context(db, tenant_id)
        busy: Any = await db.scalar(
            update(Job)
            .where(Job.idempotency_key == "busy")
            .values(lease_until=utcnow() - timedelta(seconds=1))
            .returning(Job.state)
        )
        purge: Any = await db.scalar(
            update(Job)
            .where(Job.kind == PURGE_KIND)
            .values(run_after=utcnow())
            .returning(Job.state)
        )
    assert (busy, purge) == (JobState.CANCELLED, JobState.RETRY_WAIT)
    await run_jobs(storage_app)
    assert (await control.get(PATH)).status_code == 404
