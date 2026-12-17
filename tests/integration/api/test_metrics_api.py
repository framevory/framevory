from decimal import Decimal
from typing import cast
from uuid import UUID

from fastapi import FastAPI
from sqlalchemy import insert
from sqlalchemy.ext.asyncio import AsyncEngine

from framevory.ai.models import UsageEvent
from framevory.provisioning.models import TokenScope
from framevory_api.services import Services
from integration.support import ClientFactory, MakeUser, create_org, run_jobs, sign_in, upload_file
from media_files import jpeg, picture

PHOTO = jpeg(picture())


def _services(app: FastAPI) -> Services:
    """Return the services of a running test application."""
    return cast("Services", app.state.services)


async def _token(app: FastAPI, name: str, scope: TokenScope) -> str:
    """Create a service token and return its secret."""
    services = _services(app)
    async with services.session_factory() as db, db.begin():
        return (await services.service_tokens.create(db, name, [scope])).secret


async def test_metrics_give_instance_totals_to_a_metrics_token(
    storage_app: FastAPI,
    storage_client: ClientFactory,
    make_user: MakeUser,
    owner_engine: AsyncEngine,
) -> None:
    """Prometheus text with jobs, files, storage and AI cost, without names; scope required."""
    await make_user("alice@example.com", admin=True)
    alice = storage_client()
    await sign_in(alice, "alice@example.com")
    alpha = await create_org(alice, "alpha")
    await upload_file(alice, alpha, "secret-name.jpg", PHOTO)
    await run_jobs(storage_app)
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
    anonymous = storage_client()
    assert (await anonymous.get("metrics")).status_code == 401
    assert (await alice.get("metrics")).status_code == 401
    anonymous.headers["Authorization"] = (
        f"Bearer {await _token(storage_app, 'billing', TokenScope.PROVISIONING)}"
    )
    refused = await anonymous.get("metrics")
    assert (refused.status_code, refused.json()["code"]) == (403, "insufficient_scope")

    monitor = storage_client()
    monitor.headers["Authorization"] = (
        f"Bearer {await _token(storage_app, 'monitor', TokenScope.METRICS)}"
    )
    response = await monitor.get("metrics")
    assert response.status_code == 200, response.text
    assert response.headers["content-type"] == "text/plain; version=0.0.4; charset=utf-8"
    lines = response.text.splitlines()
    assert "# TYPE framevory_jobs gauge" in lines
    assert 'framevory_jobs{kind="upload.verify",state="succeeded"} 1' in lines
    assert 'framevory_assets{status="ready"} 1' in lines
    assert 'framevory_organizations{state="active"} 1' in lines
    assert f"framevory_stored_bytes {len(PHOTO)}" in lines
    assert 'framevory_ai_cost_today{currency="EUR"} 0.25' in lines
    assert any(line.startswith("framevory_jobs_oldest_waiting_seconds ") for line in lines)
    for private in ("alpha", "secret-name", "alice"):
        assert private not in response.text
