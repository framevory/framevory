import asyncio
import hashlib
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any, cast
from uuid import UUID

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import insert, select, text
from sqlalchemy.ext.asyncio import AsyncEngine

from framevory.ai.models import UsageEvent
from framevory.db.context import set_request_context, set_worker_context
from framevory.jobs.handlers import SNAPSHOT_KIND, maintenance_job
from framevory.quotas.errors import AiQuotaExceededError
from framevory.quotas.models import UsageEntry
from framevory.quotas.service import QuotaBudget
from framevory_api.services import Services
from integration.support import (
    ClientFactory,
    MakeUser,
    create_org,
    invite_and_join,
    run_jobs,
    send_part,
    sign_in,
    start_upload,
    upload_file,
)
from media_files import jpeg, picture
from video_files import video

PARALLEL_UPLOADS = 4
JPEG_HEADER = b"\xff\xd8\xff\xe0\x00\x10JFIF\x00"


def _services(app: FastAPI) -> Services:
    """Return the services of a running test application."""
    return cast("Services", app.state.services)


async def _alpha(
    clients: ClientFactory, make_user: MakeUser
) -> tuple[AsyncClient, str, AsyncClient, AsyncClient]:
    """Return the instance admin, alpha, an organization admin and an editor of alpha."""
    await make_user("root@example.com", admin=True)
    root = clients()
    await sign_in(root, "root@example.com")
    alpha = await create_org(root, "alpha")
    members = []
    for email, role in (("olga@example.com", "admin"), ("eddie@example.com", "editor")):
        await make_user(email)
        member = clients()
        await sign_in(member, email)
        await invite_and_join(root, member, alpha, email, role)
        members.append(member)
    return root, alpha, members[0], members[1]


async def _set(root: AsyncClient, org_id: str, **limits: Any) -> dict[str, Any]:
    """Replace the quotas of an organization as the instance admin."""
    response = await root.put(f"admin/organizations/{org_id}/quotas", json=limits)
    assert response.status_code == 200, response.text
    return cast("dict[str, Any]", response.json())


async def _assets(client: AsyncClient, org_id: str) -> list[dict[str, Any]]:
    """Return the assets of an organization."""
    return cast("list[dict[str, Any]]", (await client.get(f"orgs/{org_id}/assets")).json()["items"])


async def _usage(engine: AsyncEngine, org_id: str, kind: str) -> list[tuple[int, str]]:
    """Return the quantity and key of each usage entry of one kind."""
    async with engine.connect() as connection:
        rows = await connection.execute(
            select(UsageEntry.quantity, UsageEntry.key)
            .where(UsageEntry.tenant_id == UUID(org_id), UsageEntry.kind == kind)
            .order_by(UsageEntry.occurred_at)
        )
        return [(quantity, key) for quantity, key in rows.all()]


def _image(shade: int) -> bytes:
    """Return a small JPEG that differs from other shades."""
    return jpeg(picture().point(lambda value: (value + shade) % 256))


async def test_quotas_are_off_by_default_and_set_by_instance_admins(
    storage_app: FastAPI, storage_client: ClientFactory, make_user: MakeUser
) -> None:
    """New organizations have no limits; only instance admins change them, with an audit event."""
    root, alpha, olga, eddie = await _alpha(storage_client, make_user)
    status = (await root.get(f"admin/organizations/{alpha}/quotas")).json()
    assert status["quotas"] == {
        "storage_bytes": None,
        "images_per_month": None,
        "video_minutes_per_month": None,
        "ai_cost_per_month": None,
        "ai_currency": None,
        "warn_percent": 80,
    }
    assert status["meters"] == []
    assert (await olga.get(f"admin/organizations/{alpha}/quotas")).status_code == 403
    assert (await olga.put(f"admin/organizations/{alpha}/quotas", json={})).status_code == 403
    updated = await _set(
        root, alpha, storage_bytes=1000, ai_cost_per_month="5.00", ai_currency="EUR"
    )
    assert updated["quotas"]["storage_bytes"] == 1000
    assert [meter["name"] for meter in updated["meters"]] == ["storage", "ai_cost"]
    own = await olga.get(f"orgs/{alpha}/usage")
    assert own.status_code == 200
    assert own.json()["quotas"] == updated["quotas"]
    assert (await eddie.get(f"orgs/{alpha}/usage")).status_code == 403
    audit = (await root.get("admin/audit")).json()["items"]
    assert audit[0]["action"] == "quota.update"
    assert audit[0]["target_id"] == alpha
    unknown = "00000000-0000-7000-8000-000000000000"
    assert (await root.get(f"admin/organizations/{unknown}/quotas")).status_code == 404
    assert (await root.put(f"admin/organizations/{unknown}/quotas", json={})).status_code == 404


@pytest.mark.parametrize(
    "limits",
    [
        {"ai_cost_per_month": "5.00"},
        {"ai_currency": "EUR"},
        {"ai_cost_per_month": "5.00", "ai_currency": "euro"},
        {"storage_bytes": -1},
        {"warn_percent": 0},
        {"images": 10},
    ],
)
async def test_invalid_quotas_are_refused(
    storage_app: FastAPI, storage_client: ClientFactory, make_user: MakeUser, limits: Any
) -> None:
    """A cost limit needs a currency, values stay in range and unknown limits are refused."""
    root, alpha, _, _ = await _alpha(storage_client, make_user)
    response = await root.put(f"admin/organizations/{alpha}/quotas", json=limits)
    assert response.status_code == 422


async def test_storage_quota_counts_open_uploads(
    storage_app: FastAPI, storage_client: ClientFactory, make_user: MakeUser
) -> None:
    """Stored and open uploads count against the limit; reading and downloads stay allowed."""
    root, alpha, _, eddie = await _alpha(storage_client, make_user)
    first, second = _image(1), _image(2)
    await _set(root, alpha, storage_bytes=len(first) + len(second) - 1, warn_percent=40)
    upload = await start_upload(eddie, alpha, "first.jpg", first)
    refused = await eddie.post(
        f"orgs/{alpha}/uploads",
        json={
            "name": "second.jpg",
            "size": len(second),
            "media_type": "image/jpeg",
            "sha256": hashlib.sha256(second).hexdigest(),
            "idempotency_key": "upload-key-0002",
        },
    )
    assert refused.status_code == 429
    assert refused.json()["code"] == "quota_exceeded"
    assert (await send_part(eddie, alpha, upload, 1, first)).status_code == 200
    assert (await eddie.post(f"orgs/{alpha}/uploads/{upload['id']}/complete")).status_code == 202
    await run_jobs(storage_app)
    status = (await root.get(f"admin/organizations/{alpha}/quotas")).json()
    assert (status["stored_bytes"], status["reserved_bytes"]) == (len(first), 0)
    assert status["meters"][0]["state"] == "warning"
    await start_upload(eddie, alpha, "smaller.jpg", second[:-1], key="upload-key-0003")
    (asset,) = await _assets(eddie, alpha)
    download = await eddie.get(f"orgs/{alpha}/assets/{asset['id']}/download")
    assert download.status_code == 200
    await _set(root, alpha)
    await start_upload(eddie, alpha, "second.jpg", second, key="upload-key-0004")


async def test_parallel_uploads_cannot_pass_the_storage_quota(
    storage_app: FastAPI, storage_client: ClientFactory, make_user: MakeUser
) -> None:
    """Uploads that start together are checked one after the other."""
    root, alpha, _, eddie = await _alpha(storage_client, make_user)
    data = _image(3)
    await _set(root, alpha, storage_bytes=2 * len(data))

    async def begin(index: int) -> int:
        """Declare one upload and return the status code."""
        response = await eddie.post(
            f"orgs/{alpha}/uploads",
            json={
                "name": f"photo-{index}.jpg",
                "size": len(data),
                "media_type": "image/jpeg",
                "sha256": hashlib.sha256(data).hexdigest(),
                "idempotency_key": f"parallel-key-{index:04d}",
            },
        )
        return response.status_code

    codes = await asyncio.gather(*(begin(index) for index in range(PARALLEL_UPLOADS)))
    assert sorted(codes) == [201, 201, 429, 429]


async def test_image_quota_fails_extra_assets_until_raised(
    storage_app: FastAPI,
    storage_client: ClientFactory,
    make_user: MakeUser,
    owner_engine: AsyncEngine,
) -> None:
    """Images past the monthly limit fail with quota_exceeded and index after a raise."""
    root, alpha, olga, eddie = await _alpha(storage_client, make_user)
    await _set(root, alpha, images_per_month=1)
    await upload_file(eddie, alpha, "one.jpg", _image(4))
    await upload_file(eddie, alpha, "two.jpg", _image(5), key="upload-key-0002")
    await run_jobs(storage_app)
    assets = await _assets(eddie, alpha)
    states = sorted((asset["status"], asset["error_code"]) for asset in assets)
    assert states == [("failed", "quota_exceeded"), ("ready", None)]
    usage = (await olga.get(f"orgs/{alpha}/usage")).json()
    assert usage["images"] == 1
    assert usage["meters"] == [
        {"name": "images", "used": 1.0, "limit": 1.0, "percent": 100, "state": "exceeded"}
    ]
    failed = next(asset for asset in assets if asset["status"] == "failed")
    await _set(root, alpha, images_per_month=2)
    assert (await olga.post(f"orgs/{alpha}/assets/{failed['id']}/reindex")).status_code == 202
    await run_jobs(storage_app)
    assert {asset["status"] for asset in await _assets(eddie, alpha)} == {"ready"}
    assert sum(quantity for quantity, _ in await _usage(owner_engine, alpha, "image_indexed")) == 2


async def test_failed_indexing_gives_back_the_image(
    storage_app: FastAPI,
    storage_client: ClientFactory,
    make_user: MakeUser,
    owner_engine: AsyncEngine,
) -> None:
    """An image that cannot be decoded does not use the monthly allowance."""
    root, alpha, _, eddie = await _alpha(storage_client, make_user)
    await _set(root, alpha, images_per_month=1)
    await upload_file(eddie, alpha, "broken.jpg", JPEG_HEADER + b"\x00" * 4096)
    await run_jobs(storage_app)
    entries = await _usage(owner_engine, alpha, "image_indexed")
    assert [quantity for quantity, _ in entries] == [1, -1]
    assert entries[1][1] == entries[0][1] + ":release"
    await upload_file(eddie, alpha, "good.jpg", _image(6), key="upload-key-0002")
    await run_jobs(storage_app)
    statuses = sorted(asset["status"] for asset in await _assets(eddie, alpha))
    assert statuses == ["failed", "ready"]


async def test_video_quota_is_checked_before_indexing(
    storage_app: FastAPI,
    storage_client: ClientFactory,
    make_user: MakeUser,
    owner_engine: AsyncEngine,
) -> None:
    """A video under the limit finishes and is metered; at the limit the next video fails."""
    root, alpha, olga, eddie = await _alpha(storage_client, make_user)
    await _set(root, alpha, video_minutes_per_month=1)
    await upload_file(eddie, alpha, "first.mp4", video(seconds=2))
    await run_jobs(storage_app)
    (first,) = await _assets(eddie, alpha)
    assert first["status"] == "ready"
    seconds = -(-first["duration_ms"] // 1000)
    metered = await _usage(owner_engine, alpha, "video_seconds_indexed")
    assert [quantity for quantity, _ in metered] == [seconds]
    assert (await olga.get(f"orgs/{alpha}/usage")).json()["video_seconds"] == seconds
    await _set(root, alpha, video_minutes_per_month=0)
    await upload_file(eddie, alpha, "second.mp4", video(seconds=2, cut_at=None), key="video-key-2")
    await run_jobs(storage_app)
    states = sorted((asset["status"], asset["error_code"]) for asset in await _assets(eddie, alpha))
    assert states == [("failed", "quota_exceeded"), ("ready", None)]


async def test_original_downloads_are_metered(
    storage_app: FastAPI,
    storage_client: ClientFactory,
    make_user: MakeUser,
    owner_engine: AsyncEngine,
) -> None:
    """Each original download adds the bytes it sent to the ledger."""
    _, alpha, _, eddie = await _alpha(storage_client, make_user)
    data = _image(7)
    await upload_file(eddie, alpha, "photo.jpg", data)
    await run_jobs(storage_app)
    (asset,) = await _assets(eddie, alpha)
    path = f"orgs/{alpha}/assets/{asset['id']}"
    assert (await eddie.get(f"{path}/download")).content == data
    partial = await eddie.get(f"{path}/download", headers={"Range": "bytes=0-99"})
    assert partial.status_code == 206
    assert (await eddie.get(f"{path}/thumbnail")).status_code == 200
    sent = [quantity for quantity, _ in await _usage(owner_engine, alpha, "egress_bytes")]
    assert sent == [len(data), 100]


async def test_storage_snapshots_are_daily(
    storage_app: FastAPI,
    storage_client: ClientFactory,
    make_user: MakeUser,
    owner_engine: AsyncEngine,
) -> None:
    """The snapshot job records the stored bytes of each organization once per UTC day."""
    _, alpha, _, eddie = await _alpha(storage_client, make_user)
    data = _image(8)
    await upload_file(eddie, alpha, "photo.jpg", data)
    await run_jobs(storage_app)
    services = _services(storage_app)
    for _ in range(2):
        async with services.session_factory() as db, db.begin():
            await set_worker_context(db)
            await services.jobs.enqueue(db, maintenance_job(SNAPSHOT_KIND))
        await run_jobs(storage_app)
    today = datetime.now(UTC).date().isoformat()
    assert await _usage(owner_engine, alpha, "storage_bytes") == [(len(data), today)]


async def test_ai_budget_counts_only_the_quota_currency(
    storage_app: FastAPI,
    storage_client: ClientFactory,
    make_user: MakeUser,
    owner_engine: AsyncEngine,
) -> None:
    """AI requests stop once the cost in the quota currency reaches the limit."""
    root, alpha, _, _ = await _alpha(storage_client, make_user)
    await _set(root, alpha, ai_cost_per_month="1.00", ai_currency="EUR")
    services = _services(storage_app)
    budget = QuotaBudget(services.session_factory, services.quotas)
    tenant = UUID(alpha)

    async def spend(cost: str, currency: str) -> None:
        """Store one priced AI request of alpha."""
        async with owner_engine.begin() as connection:
            await connection.execute(
                insert(UsageEvent).values(
                    tenant_id=tenant,
                    task="vision",
                    purpose="indexing",
                    provider="openai",
                    model="vision-model",
                    configured_by="instance",
                    status="succeeded",
                    estimated_cost=Decimal(cost),
                    currency=currency,
                )
            )

    await spend("0.60", "EUR")
    await spend("5.00", "USD")
    await budget.check(tenant)
    await spend("0.40", "EUR")
    with pytest.raises(AiQuotaExceededError):
        await budget.check(tenant)
    status = (await root.get(f"admin/organizations/{alpha}/quotas")).json()
    assert status["ai_cost"] == {"EUR": "1.00000000", "USD": "5.00000000"}
    assert status["meters"][0]["state"] == "exceeded"


async def test_usage_of_another_organization_stays_hidden(
    storage_app: FastAPI, storage_client: ClientFactory, make_user: MakeUser
) -> None:
    """The usage functions return nothing for an organization outside the request context."""
    root, alpha, _, eddie = await _alpha(storage_client, make_user)
    beta = await create_org(root, "beta")
    await upload_file(eddie, alpha, "photo.jpg", _image(9))
    await run_jobs(storage_app)
    services = _services(storage_app)
    async with services.session_factory() as db, db.begin():
        await set_request_context(db, tenant_id=UUID(beta))
        rows = (
            await db.execute(
                text("SELECT * FROM organization_usage(:tenant, now())"),
                {"tenant": UUID(alpha)},
            )
        ).all()
        costs = (
            await db.execute(
                text("SELECT * FROM organization_ai_cost(:tenant, now())"),
                {"tenant": UUID(alpha)},
            )
        ).all()
        entries = (await db.scalars(select(UsageEntry.id))).all()
    assert (rows, costs, entries) == ([], [], [])
