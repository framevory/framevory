import asyncio
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any, cast
from uuid import UUID

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import func, insert, select, text
from sqlalchemy.ext.asyncio import AsyncEngine

from framevory.ai.models import UsageEvent
from framevory.cli import build_parser
from framevory.config.secrets import SecretResolver
from framevory.db.context import set_worker_context
from framevory.orgs.access import OrganizationSuspendedError
from framevory.provisioning.models import ServiceToken, TokenScope
from framevory.quotas.service import QuotaBudget
from framevory.sources.models import SyncRun
from framevory.sources.service import sync_job
from framevory_api.services import Services
from integration.support import (
    ClientFactory,
    MakeUser,
    create_org,
    run_jobs,
    sign_in,
    start_upload,
    upload_file,
)
from media_files import jpeg, picture

PROVISIONING = "provisioning/organizations"
PARALLEL_CALLS = 4
JPEG = jpeg(picture())


def _services(app: FastAPI) -> Services:
    """Return the services of a running test application."""
    return cast("Services", app.state.services)


async def _token(app: FastAPI, name: str, *scopes: TokenScope) -> str:
    """Create a service token and return its secret."""
    services = _services(app)
    async with services.session_factory() as db, db.begin():
        issued = await services.service_tokens.create(db, name, scopes)
    return issued.secret


async def _control_plane(app: FastAPI, clients: ClientFactory) -> AsyncClient:
    """Return a client that sends a provisioning token."""
    client = clients()
    secret = await _token(app, "billing", TokenScope.PROVISIONING)
    client.headers["Authorization"] = f"Bearer {secret}"
    return client


def _body(name: str = "Acme Studio", **extra: Any) -> dict[str, Any]:
    """Return a provisioning request for the owner at acme."""
    return {"name": name, "owner_email": "owner@acme.example", **extra}


async def test_service_tokens_guard_the_provisioning_api(
    storage_app: FastAPI, storage_client: ClientFactory, make_user: MakeUser
) -> None:
    """Only an active token with the provisioning scope opens the API; sessions do not."""
    path = f"{PROVISIONING}/acme"
    anonymous = storage_client()
    missing = await anonymous.get(path)
    assert (missing.status_code, missing.json()["code"]) == (401, "not_authenticated")
    anonymous.headers["Authorization"] = "Bearer fvt_wrong"
    wrong = await anonymous.get(path)
    assert (wrong.status_code, wrong.json()["code"]) == (401, "invalid_token")
    metrics = storage_client()
    metrics.headers["Authorization"] = (
        f"Bearer {await _token(storage_app, 'monitor', TokenScope.METRICS)}"
    )
    scoped = await metrics.get(path)
    assert (scoped.status_code, scoped.json()["code"]) == (403, "insufficient_scope")
    await make_user("root@example.com", admin=True)
    root = storage_client()
    await sign_in(root, "root@example.com")
    assert (await root.put(path, json=_body())).status_code == 401
    control = await _control_plane(storage_app, storage_client)
    assert (await control.get(path)).status_code == 404
    assert (await control.put(path, json=_body())).status_code == 201
    services = _services(storage_app)
    async with services.session_factory() as db, db.begin():
        used = await db.scalar(
            select(ServiceToken.last_used_at).where(ServiceToken.name == "billing")
        )
        assert used is not None
        await services.service_tokens.revoke(db, "billing")
    revoked = await control.get(path)
    assert (revoked.status_code, revoked.json()["code"]) == (401, "invalid_token")


async def test_provisioning_creates_once_and_updates_after(
    storage_app: FastAPI, storage_client: ClientFactory, make_user: MakeUser
) -> None:
    """The first call creates the organization and the owner invitation; later calls update it."""
    control = await _control_plane(storage_app, storage_client)
    created = await control.put(f"{PROVISIONING}/acme", json=_body())
    assert created.status_code == 201, created.text
    body = created.json()
    assert (body["created"], body["organization"]["slug"]) == (True, "acme")
    assert body["organization"]["suspended_at"] is None
    token = body["invitation_url"].split("#token=")[1]
    again = await control.put(
        f"{PROVISIONING}/acme",
        json=_body("Acme Pictures", quotas={"storage_bytes": 10**9, "warn_percent": 90}),
    )
    assert again.status_code == 200
    assert (again.json()["created"], again.json()["invitation_url"]) == (False, None)
    assert again.json()["organization"]["name"] == "Acme Pictures"
    await make_user("owner@acme.example")
    owner = storage_client()
    await sign_in(owner, "owner@acme.example")
    accepted = await owner.post("invitations/accept", json={"token": token})
    assert accepted.status_code == 200, accepted.text
    (organization,) = (await owner.get("orgs")).json()
    assert (organization["name"], organization["role"], organization["suspended"]) == (
        "Acme Pictures",
        "admin",
        False,
    )
    state = (await control.get(f"{PROVISIONING}/acme")).json()
    assert state["member_count"] == 1
    assert state["quota"]["quotas"]["storage_bytes"] == 10**9
    assert state["quota"]["quotas"]["warn_percent"] == 90
    kept = await control.put(f"{PROVISIONING}/acme", json=_body("Acme Pictures"))
    assert kept.json()["organization"]["name"] == "Acme Pictures"
    status = (await control.get(f"{PROVISIONING}/acme")).json()["quota"]["quotas"]
    assert status["storage_bytes"] == 10**9
    await make_user("root@example.com", admin=True)
    root = storage_client()
    await sign_in(root, "root@example.com")
    actions = [
        (event["action"], event["details"].get("token"))
        for event in (await root.get("admin/audit")).json()["items"]
    ]
    assert ("provisioning.organization.create", "billing") in actions
    assert ("provisioning.organization.update", "billing") in actions


async def test_parallel_provisioning_creates_one_organization(
    storage_app: FastAPI, storage_client: ClientFactory, owner_engine: AsyncEngine
) -> None:
    """Retries that arrive together create one organization and one invitation."""
    control = await _control_plane(storage_app, storage_client)
    responses = await asyncio.gather(
        *(control.put(f"{PROVISIONING}/acme", json=_body()) for _ in range(PARALLEL_CALLS))
    )
    assert sorted(response.status_code for response in responses) == [200, 200, 200, 201]
    async with owner_engine.connect() as connection:
        organizations = await connection.scalar(
            text("SELECT count(*) FROM organizations WHERE slug = 'acme'")
        )
        invitations = await connection.scalar(text("SELECT count(*) FROM invitations"))
    assert (organizations, invitations) == (1, 1)


async def test_owner_invitation_is_issued_again(
    storage_app: FastAPI, storage_client: ClientFactory
) -> None:
    """A new owner invitation replaces the pending one of the same address."""
    control = await _control_plane(storage_app, storage_client)
    first = (await control.put(f"{PROVISIONING}/acme", json=_body())).json()["invitation_url"]
    response = await control.post(
        f"{PROVISIONING}/acme/owner-invitation", json={"email": "owner@acme.example"}
    )
    assert response.status_code == 200
    second = response.json()["invitation_url"]
    assert second != first
    anonymous = storage_client()
    old = await anonymous.post("invitations/preview", json={"token": first.split("#token=")[1]})
    assert old.json()["code"] == "invalid_invitation"
    new = await anonymous.post("invitations/preview", json={"token": second.split("#token=")[1]})
    assert (new.status_code, new.json()["role"]) == (200, "admin")


async def test_invalid_requests_are_refused(
    storage_app: FastAPI, storage_client: ClientFactory
) -> None:
    """Bad slugs, unknown organizations and wrong ranges get clear errors."""
    control = await _control_plane(storage_app, storage_client)
    assert (await control.put(f"{PROVISIONING}/Bad_Slug", json=_body())).status_code == 422
    assert (await control.post(f"{PROVISIONING}/nobody/suspend")).status_code == 404
    await control.put(f"{PROVISIONING}/acme", json=_body())
    usage = f"{PROVISIONING}/acme/usage"
    backwards = await control.get(usage, params={"since": "2026-12-02", "until": "2026-12-01"})
    assert (backwards.status_code, backwards.json()["code"]) == (422, "invalid_range")
    long = await control.get(usage, params={"since": "2025-01-01", "until": "2026-12-01"})
    assert long.json()["code"] == "invalid_range"
    cost = await control.put(
        f"{PROVISIONING}/acme", json=_body(quotas={"ai_cost_per_month": "1.00"})
    )
    assert cost.status_code == 422


async def _alpha(clients: ClientFactory, make_user: MakeUser) -> tuple[AsyncClient, str]:
    """Return the admin of alpha, created by an instance admin, and the organization id."""
    await make_user("alice@example.com", admin=True)
    alice = clients()
    await sign_in(alice, "alice@example.com")
    return alice, await create_org(alice, "alpha")


async def test_suspension_stops_new_work_and_keeps_reading(
    storage_app: FastAPI,
    storage_client: ClientFactory,
    make_user: MakeUser,
    media_root: Path,
) -> None:
    """Uploads, syncs, indexing, AI and new shares stop; reading and downloads continue."""
    (media_root / "photo.jpg").write_bytes(JPEG)
    alice, alpha = await _alpha(storage_client, make_user)
    source = await alice.post(
        f"orgs/{alpha}/sources", json={"kind": "local", "name": "Media", "root_id": "media"}
    )
    assert source.status_code == 201, source.text
    await run_jobs(storage_app)
    (asset,) = (await alice.get(f"orgs/{alpha}/assets")).json()["items"]
    await upload_file(alice, alpha, "late.jpg", jpeg(picture(200, 100)))
    control = await _control_plane(storage_app, storage_client)
    suspended = await control.post(f"{PROVISIONING}/alpha/suspend")
    assert suspended.json()["suspended_at"] is not None
    (organization,) = (await alice.get("orgs")).json()
    assert organization["suspended"] is True
    await run_jobs(storage_app)
    late = next(
        item
        for item in (await alice.get(f"orgs/{alpha}/assets")).json()["items"]
        if item["name"] == "late.jpg"
    )
    assert (late["status"], late["error_code"]) == ("failed", "organization_suspended")
    refused = [
        await alice.post(
            f"orgs/{alpha}/uploads",
            json={
                "name": "new.jpg",
                "size": 10,
                "media_type": "image/jpeg",
                "sha256": "0" * 64,
                "idempotency_key": "upload-key-0009",
            },
        ),
        await alice.post(f"orgs/{alpha}/sources/{source.json()['id']}/sync"),
        await alice.post(
            f"orgs/{alpha}/sources", json={"kind": "local", "name": "More", "root_id": "media"}
        ),
        await alice.post(f"orgs/{alpha}/assets/{asset['id']}/reindex"),
        await alice.post(
            f"orgs/{alpha}/shares",
            json={"target_type": "asset", "target_id": asset["id"], "expires_in_days": 7},
        ),
    ]
    assert [(r.status_code, r.json()["code"]) for r in refused] == [
        (403, "organization_suspended")
    ] * len(refused)
    assert (await alice.get(f"orgs/{alpha}/assets/{asset['id']}/download")).content == JPEG
    assert (await alice.post(f"orgs/{alpha}/search", json={"query": "photo"})).status_code == 200
    services = _services(storage_app)
    with pytest.raises(OrganizationSuspendedError):
        await QuotaBudget(services.session_factory, services.quotas).check(UUID(alpha))
    async with services.session_factory() as db, db.begin():
        await set_worker_context(db)
        due = (await db.execute(text("SELECT * FROM due_source_refs('0 minutes', 10)"))).all()
        await services.jobs.enqueue(db, sync_job(UUID(alpha), UUID(source.json()["id"])))
    assert due == []
    await run_jobs(storage_app)
    async with services.session_factory() as db, db.begin():
        await set_worker_context(db, UUID(alpha))
        runs = await db.scalar(select(func.count()).select_from(SyncRun))
    assert runs == 1
    resumed = await control.post(f"{PROVISIONING}/alpha/resume")
    assert resumed.json()["suspended_at"] is None
    await run_jobs(storage_app)
    statuses = {
        item["name"]: item["status"]
        for item in (await alice.get(f"orgs/{alpha}/assets")).json()["items"]
    }
    assert statuses == {"photo.jpg": "ready", "late.jpg": "ready"}
    await start_upload(alice, alpha, "new.jpg", JPEG, key="upload-key-0010")


async def test_daily_usage_lists_metered_amounts_and_ai_cost(
    storage_app: FastAPI,
    storage_client: ClientFactory,
    make_user: MakeUser,
    owner_engine: AsyncEngine,
) -> None:
    """Billing reads image, egress and AI cost per UTC day."""
    alice, alpha = await _alpha(storage_client, make_user)
    await upload_file(alice, alpha, "photo.jpg", JPEG)
    await run_jobs(storage_app)
    (asset,) = (await alice.get(f"orgs/{alpha}/assets")).json()["items"]
    await alice.get(f"orgs/{alpha}/assets/{asset['id']}/download")
    async with owner_engine.begin() as connection:
        await connection.execute(
            insert(UsageEvent).values(
                tenant_id=UUID(alpha),
                task="vision",
                purpose="indexing",
                provider="openai",
                model="vision-model",
                configured_by="instance",
                status="succeeded",
                estimated_cost=Decimal("0.25"),
                currency="EUR",
            )
        )
    control = await _control_plane(storage_app, storage_client)
    today = datetime.now(UTC).date()
    response = await control.get(
        f"{PROVISIONING}/alpha/usage",
        params={"since": str(today - timedelta(days=1)), "until": str(today)},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["amounts"] == [
        {"day": str(today), "kind": "egress_bytes", "quantity": len(JPEG)},
        {"day": str(today), "kind": "image_indexed", "quantity": 1},
    ]
    assert body["ai_cost"] == [{"day": str(today), "currency": "EUR", "cost": "0.25000000"}]
    earlier = await control.get(
        f"{PROVISIONING}/alpha/usage",
        params={"since": str(date(2026, 1, 1)), "until": str(date(2026, 1, 31))},
    )
    assert (earlier.json()["amounts"], earlier.json()["ai_cost"]) == ([], [])


async def test_token_commands_print_the_secret_once(
    storage_app: FastAPI,
    storage_client: ClientFactory,
    secrets: SecretResolver,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """The command line creates, lists and revokes tokens; the secret appears only on create."""
    config = _services(storage_app).config

    async def run(*argv: str) -> int:
        """Run one framevory-admin command."""
        args = build_parser().parse_args(argv)
        return cast("int", await args.handler(args, config, secrets))

    assert await run("token", "create", "--name", "billing", "--scope", "provisioning") == 0
    secret = capsys.readouterr().out.strip()
    assert secret.startswith("fvt_")
    client = storage_client()
    client.headers["Authorization"] = f"Bearer {secret}"
    assert (await client.get(f"{PROVISIONING}/nobody")).status_code == 404
    assert await run("token", "list") == 0
    listed = capsys.readouterr().out
    assert listed.startswith("billing\tprovisioning\t")
    assert secret not in listed
    assert await run("token", "revoke", "--name", "billing") == 0
    assert (await client.get(f"{PROVISIONING}/nobody")).status_code == 401
