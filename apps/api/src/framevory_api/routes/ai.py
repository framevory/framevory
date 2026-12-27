from dataclasses import asdict
from datetime import timedelta
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Path, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from framevory.ai.editor import ConnectionInput, PolicyInput, TaskInput
from framevory.ai.gateway import HealthResult
from framevory.ai.ports import ModelInfo
from framevory.ai.registry import DISPLAY_ORDER, PROVIDERS, AiTask
from framevory.ai.settings import AccountInput, EndpointView, OverrideInput, task_views
from framevory.audit.models import AuditResult
from framevory.audit.service import AuditEntry
from framevory.common.clock import utcnow
from framevory.orgs.access import OrgAccess
from framevory.orgs.models import Role
from framevory_api.ai_schemas import (
    AccountIn,
    AiPolicyIn,
    ConnectionChangeIn,
    ConnectionIn,
    ConnectionOut,
    DailyUsageOut,
    EndpointOut,
    HealthResultOut,
    InstanceAiOut,
    InstanceEndpointOut,
    InstanceTaskIn,
    InstanceTaskOut,
    ModelOut,
    ModelsOut,
    OrgAiOut,
    OrgTaskOut,
    OverrideIn,
    PricingOut,
    ProviderOut,
    TaskLimitsOut,
    UsageOut,
    UsageTotalOut,
)
from framevory_api.deps import Db, InstanceAdmin, Member, ServicesDep
from framevory_api.services import Services

router = APIRouter(tags=["ai"])

ConnectionId = Annotated[str, Path(min_length=1, max_length=64)]


def _endpoint(view: EndpointView, *, show_address: bool = True) -> EndpointOut:
    """Describe an endpoint; organization admins do not see instance addresses."""
    return EndpointOut(
        provider=view.provider,
        model=view.model,
        base_url=view.base_url if show_address else None,
        has_key=view.has_key,
    )


def _instance_endpoint(view: EndpointView) -> InstanceEndpointOut:
    """Describe an endpoint of the instance with its connection."""
    return InstanceEndpointOut(**asdict(view))


def _connection(body: ConnectionChangeIn) -> ConnectionInput:
    """Return what an admin entered for a connection."""
    return ConnectionInput(name=body.name, base_url=body.base_url, api_key=body.api_key)


def _models(models: list[ModelInfo]) -> ModelsOut:
    """Return the models that an admin can select."""
    return ModelsOut(models=[ModelOut(id=model.id, name=model.name) for model in models])


async def _org_ai(services: Services, db: AsyncSession, access: OrgAccess) -> OrgAiOut:
    """Describe the organization's AI settings."""
    settings = services.ai.settings
    tasks = await settings.org_tasks(db, access)
    policy = await settings.policy(db)
    return OrgAiOut(
        mode=policy.mode,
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
        endpoints=list(policy.org_endpoints),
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


async def _instance_ai(services: Services, db: AsyncSession) -> InstanceAiOut:
    """Describe the AI settings of the instance without secrets."""
    loader = services.ai.instance
    instance = await loader.read(db)
    used: dict[str, list[AiTask]] = {}
    for choice in instance.choices():
        for connection in choice.connections:
            tasks = used.setdefault(connection.id, [])
            if choice.task not in tasks:
                tasks.append(choice.task)
    connections = sorted(
        instance.connections.values(),
        key=lambda item: (DISPLAY_ORDER.index(item.provider), item.name or "", item.id),
    )
    return InstanceAiOut(
        editable=loader.editable,
        mode=instance.policy.mode,
        policy_origin=instance.policy.origin,
        providers=[
            ProviderOut(
                provider=name,
                tasks=[task for task in AiTask if task in PROVIDERS[name].tasks],
                default_base_url=PROVIDERS[name].default_base_url,
                requires_key=PROVIDERS[name].requires_key,
                self_hosted=PROVIDERS[name].self_hosted,
            )
            for name in DISPLAY_ORDER
        ],
        connections=[
            ConnectionOut(
                id=connection.id,
                provider=connection.provider,
                name=connection.name,
                base_url=connection.address,
                has_key=connection.has_key,
                origin=connection.origin,
                in_config=connection.id in loader.configured,
                tasks=used.get(connection.id, []),
            )
            for connection in connections
        ],
        tasks=[
            InstanceTaskOut(
                task=view.task,
                origin=view.origin,
                endpoint=_instance_endpoint(view.endpoint),
                limits=TaskLimitsOut(**asdict(view.limits)),
                fallback=_instance_endpoint(view.fallback) if view.fallback else None,
                pricing=PricingOut(**view.pricing.model_dump()) if view.pricing else None,
                profile=view.profile,
                dimensions=view.dimensions,
            )
            for view in task_views(instance)
        ],
        allow_org_overrides=instance.policy.allow_org_overrides,
        org_providers=list(instance.policy.org_providers),
        org_endpoints=list(instance.policy.org_endpoints),
    )


@router.get("/admin/providers")
async def instance_providers(admin: InstanceAdmin, services: ServicesDep, db: Db) -> InstanceAiOut:
    """Show the AI connections, tasks and policy of the instance."""
    return await _instance_ai(services, db)


@router.post("/admin/providers/connections", status_code=status.HTTP_201_CREATED)
async def add_ai_connection(
    body: ConnectionIn, admin: InstanceAdmin, services: ServicesDep, db: Db
) -> InstanceAiOut:
    """Connect a provider or a server after its model list was read."""
    await services.ai.editor.add_connection(db, admin.user_id, body.provider, _connection(body))
    return await _instance_ai(services, db)


@router.put("/admin/providers/connections/{connection_id}")
async def change_ai_connection(
    connection_id: ConnectionId,
    body: ConnectionChangeIn,
    admin: InstanceAdmin,
    services: ServicesDep,
    db: Db,
) -> InstanceAiOut:
    """Change the key, name or address of a connection for every task that uses it."""
    await services.ai.editor.change_connection(db, admin.user_id, connection_id, _connection(body))
    return await _instance_ai(services, db)


@router.delete(
    "/admin/providers/connections/{connection_id}", status_code=status.HTTP_204_NO_CONTENT
)
async def delete_ai_connection(
    connection_id: ConnectionId, admin: InstanceAdmin, services: ServicesDep, db: Db
) -> None:
    """Remove a stored connection that no task needs."""
    await services.ai.editor.delete_connection(db, admin.user_id, connection_id)


@router.get("/admin/providers/connections/{connection_id}/models")
async def list_ai_models(
    connection_id: ConnectionId, task: AiTask, admin: InstanceAdmin, services: ServicesDep
) -> ModelsOut:
    """Ask the provider which models it offers now for a task."""
    return _models(await services.ai.editor.models(connection_id, task))


@router.put("/admin/providers/tasks/{task}")
async def set_instance_task(
    task: AiTask, body: InstanceTaskIn, admin: InstanceAdmin, services: ServicesDep, db: Db
) -> InstanceAiOut:
    """Select what serves a task after each model answered a small request."""
    value = TaskInput.model_validate(body.model_dump())
    await services.ai.editor.set_task(db, admin.user_id, task, value)
    return await _instance_ai(services, db)


@router.delete("/admin/providers/tasks/{task}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_instance_task(
    task: AiTask, admin: InstanceAdmin, services: ServicesDep, db: Db
) -> None:
    """Return a task to the configuration file."""
    await services.ai.editor.delete_task(db, admin.user_id, task)


@router.put("/admin/providers/policy")
async def set_ai_policy(
    body: AiPolicyIn, admin: InstanceAdmin, services: ServicesDep, db: Db
) -> InstanceAiOut:
    """Set where inference may run and what organizations may choose."""
    value = PolicyInput(
        mode=body.mode,
        allow_org_overrides=body.allow_org_overrides,
        org_providers=tuple(body.org_providers),
        org_endpoints=tuple(body.org_endpoints),
    )
    await services.ai.editor.set_policy(db, admin.user_id, value)
    return await _instance_ai(services, db)


@router.delete("/admin/providers/policy", status_code=status.HTTP_204_NO_CONTENT)
async def delete_ai_policy(admin: InstanceAdmin, services: ServicesDep, db: Db) -> None:
    """Return to the policy of the configuration file."""
    await services.ai.editor.delete_policy(db, admin.user_id)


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


@router.post("/orgs/{org_id}/ai/{task}/models")
async def list_org_models(
    task: AiTask, body: AccountIn, access: Member, services: ServicesDep, db: Db
) -> ModelsOut:
    """Ask a provider which models the organization account can use; admins only."""
    value = AccountInput(provider=body.provider, base_url=body.base_url, api_key=body.api_key)
    return _models(await services.ai.settings.models(db, access, task, value))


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
