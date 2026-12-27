import time
from collections.abc import Awaitable, Callable
from typing import Literal

from fastapi import APIRouter
from sqlalchemy import text

from framevory import __version__
from framevory.ai.registry import AiTask
from framevory.ai.settings import InstanceTaskView
from framevory.common.errors import DomainError
from framevory_api.deps import Db, InstanceAdmin, ServicesDep
from framevory_api.services import Services
from framevory_api.system_schemas import (
    AiRouteOut,
    FailedJobOut,
    HealthCheckOut,
    InstanceHealthOut,
    InstanceJobsOut,
    JobCountOut,
)

router = APIRouter(prefix="/admin", tags=["admin"])

FAILED_JOBS = 50
_OVERVIEW = text("SELECT kind, state, jobs, oldest_due FROM job_overview()")
_FAILED = text(
    "SELECT id, tenant_id, kind, error_code, attempt, finished_at FROM recent_failed_jobs(:rows)"
)


async def _check(
    name: Literal["database", "redis", "storage"], probe: Callable[[], Awaitable[object]]
) -> HealthCheckOut:
    """Run one dependency check and time it."""
    started = time.monotonic()
    error: str | None = None
    try:
        await probe()
    except DomainError as exc:
        error = exc.code
    except Exception:
        error = "unavailable"
    return HealthCheckOut(
        name=name,
        status="failed" if error else "ok",
        latency_ms=round((time.monotonic() - started) * 1000),
        error_code=error,
    )


async def _ai_route(services: Services, task: AiTask, view: InstanceTaskView | None) -> AiRouteOut:
    """Summarize the instance default of one task without a provider call."""
    if view is None:
        return AiRouteOut(
            task=task, status="not_configured", provider=None, model=None, has_fallback=False
        )
    ready = await services.ai.gateway.available(None, task)
    return AiRouteOut(
        task=task,
        status="ready" if ready else "blocked",
        provider=view.endpoint.provider,
        model=view.endpoint.model,
        has_fallback=view.fallback is not None,
    )


@router.get("/health")
async def instance_health(admin: InstanceAdmin, services: ServicesDep, db: Db) -> InstanceHealthOut:
    """Check the services and summarize the AI routes; instance admins only."""
    checks = [
        await _check("database", lambda: db.execute(text("SELECT 1"))),
        await _check("redis", services.redis.ping),
        await _check("storage", services.managed.bucket.check),
    ]
    views = {view.task: view for view in await services.ai.settings.instance_tasks(db)}
    ai = [await _ai_route(services, task, views.get(task)) for task in AiTask]
    return InstanceHealthOut(version=__version__, checks=checks, ai=ai)


@router.get("/jobs")
async def instance_jobs(admin: InstanceAdmin, db: Db) -> InstanceJobsOut:
    """Count jobs by kind and state and list recent failures; instance admins only."""
    counts = await db.execute(_OVERVIEW)
    failed = await db.execute(_FAILED, {"rows": FAILED_JOBS})
    return InstanceJobsOut(
        counts=[
            JobCountOut(kind=kind, state=state, count=count, oldest_due=oldest)
            for kind, state, count, oldest in counts
        ],
        failed=[
            FailedJobOut(
                id=job_id,
                organization_id=tenant_id,
                kind=kind,
                error_code=error_code,
                attempt=attempt,
                finished_at=finished_at,
            )
            for job_id, tenant_id, kind, error_code, attempt, finished_at in failed
        ],
    )
