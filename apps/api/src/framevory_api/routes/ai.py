from dataclasses import asdict
from datetime import timedelta
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from framevory.ai.gateway import HealthResult
from framevory.ai.registry import AiTask
from framevory.ai.settings import EndpointView, OverrideInput
from framevory.audit.models import AuditResult
from framevory.audit.service import AuditEntry
from framevory.common.clock import utcnow
from framevory.orgs.access import OrgAccess
from framevory.orgs.models import Role
from framevory_api.ai_schemas import (
    DailyUsageOut,
    EndpointOut,
    HealthResultOut,
    InstanceAiOut,
    InstanceTaskOut,
    OrgAiOut,
    OrgTaskOut,
    OverrideIn,
    PricingOut,
    TaskLimitsOut,
    UsageOut,
    UsageTotalOut,
)
from framevory_api.deps import Db, InstanceAdmin, Member, ServicesDep
from framevory_api.services import Services

router = APIRouter(tags=["ai"])


def _endpoint(view: EndpointView, *, show_address: bool = True) -> EndpointOut:
    """Describe an endpoint; organization admins do not see instance addresses."""
    return EndpointOut(
        provider=view.provider,
        model=view.model,
        base_url=view.base_url if show_address else None,
        has_key=view.has_key,
    )


async def _org_ai(services: Services, db: AsyncSession, access: OrgAccess) -> OrgAiOut:
    """Describe the organization's AI settings."""
    settings = services.ai.settings
    tasks = await settings.org_tasks(db, access)
    return OrgAiOut(
        mode=settings.mode,
        tasks=[
            OrgTaskOut(
                task=view.task,
                instance=_endpoint(view.instance, show_address=False) if view.instance else None,
                override=_endpoint(view.override) if view.override else None,
                override_allowed=view.override_allowed,
                override_blocked=view.override_blocked,
                providers=list(view.providers),
            )
            for view in tasks
        ],
        endpoints=settings.allowed_endpoints(),
    )


async def _record_checks(
    services: Services,
    db: AsyncSession,
    results: list[HealthResult],
    *,
    actor: UUID,
    tenant_id: UUID | None,
) -> list[HealthResultOut]:
    """Audit each test request and return the outcomes."""
    for result in results:
        await services.audit.record(
            db,
            AuditEntry(
                action="ai.provider.test",
                result=AuditResult.SUCCESS if result.ok else AuditResult.FAILURE,
                tenant_id=tenant_id,
                actor_user_id=actor,
                target_type="ai_task",
                target_id=result.task,
                details={
                    "provider": result.provider,
                    "model": result.model,
                    "fallback": str(result.fallback).lower(),
                    **({"error_code": result.error_code} if result.error_code else {}),
                },
            ),
        )
    return [HealthResultOut(**asdict(result)) for result in results]


@router.get("/admin/providers")
async def instance_providers(admin: InstanceAdmin, services: ServicesDep) -> InstanceAiOut:
    """Show the instance AI defaults and the organization policy."""
    settings = services.ai.settings
    return InstanceAiOut(
        mode=settings.mode,
        tasks=[
            InstanceTaskOut(
                task=view.task,
                endpoint=_endpoint(view.endpoint),
                limits=TaskLimitsOut(**asdict(view.limits)),
                fallback=_endpoint(view.fallback) if view.fallback else None,
                pricing=PricingOut(**view.pricing.model_dump()) if view.pricing else None,
                profile=view.profile,
                dimensions=view.dimensions,
            )
            for view in settings.instance_tasks()
        ],
        allow_org_overrides=settings.config.allow_org_overrides,
        org_providers=list(settings.config.org_providers),
        org_endpoints=settings.allowed_endpoints(),
    )


@router.post("/admin/providers/{task}/test")
async def test_instance_provider(
    task: AiTask, admin: InstanceAdmin, services: ServicesDep, db: Db
) -> list[HealthResultOut]:
    """Send a small request to the instance endpoints of a task."""
    results = await services.ai.gateway.check(task)
    return await _record_checks(services, db, results, actor=admin.user_id, tenant_id=None)


@router.get("/orgs/{org_id}/ai")
async def org_ai(access: Member, services: ServicesDep, db: Db) -> OrgAiOut:
    """Show which providers serve the organization; admins only."""
    return await _org_ai(services, db, access)


@router.put("/orgs/{org_id}/ai/{task}")
async def set_org_provider(
    task: AiTask, body: OverrideIn, access: Member, services: ServicesDep, db: Db
) -> OrgAiOut:
    """Use the organization's own provider for a task, inside the instance policy."""
    value = OverrideInput(
        provider=body.provider, model=body.model, base_url=body.base_url, api_key=body.api_key
    )
    await services.ai.settings.set_override(db, access, task, value)
    await db.flush()
    return await _org_ai(services, db, access)


@router.delete("/orgs/{org_id}/ai/{task}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_org_provider(task: AiTask, access: Member, services: ServicesDep, db: Db) -> None:
    """Return a task to the instance default."""
    await services.ai.settings.delete_override(db, access, task)


@router.post("/orgs/{org_id}/ai/{task}/test")
async def test_org_provider(
    task: AiTask, access: Member, services: ServicesDep, db: Db
) -> list[HealthResultOut]:
    """Send a small request to the endpoints that serve the organization; admins only."""
    access.require(Role.ADMIN)
    results = await services.ai.gateway.check(task, access.tenant_id)
    return await _record_checks(
        services, db, results, actor=access.user_id, tenant_id=access.tenant_id
    )


@router.get("/orgs/{org_id}/ai-usage")
async def org_usage(
    access: Member,
    services: ServicesDep,
    db: Db,
    days: Annotated[int, Query(ge=1, le=366)] = 30,
) -> UsageOut:
    """Sum the organization's AI requests, tokens and estimated costs; admins only."""
    access.require(Role.ADMIN)
    since = utcnow() - timedelta(days=days)
    usage = services.ai.usage
    totals = await usage.totals(db, access.tenant_id, since)
    daily = await usage.daily(db, access.tenant_id, since)
    return UsageOut(
        since=since,
        totals=[UsageTotalOut(**asdict(total)) for total in totals],
        daily=[DailyUsageOut(**asdict(day)) for day in daily],
    )
