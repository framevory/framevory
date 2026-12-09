import time
from collections.abc import Awaitable, Callable
from typing import Literal

from fastapi import APIRouter
from sqlalchemy import text

from framevory import __version__
from framevory.common.errors import DomainError
from framevory_api.deps import Db, InstanceAdmin, ServicesDep
from framevory_api.system_schemas import (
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


@router.get("/health")
async def instance_health(admin: InstanceAdmin, services: ServicesDep, db: Db) -> InstanceHealthOut:
    """Check the database, Redis and managed storage; instance admins only."""
    checks = [
        await _check("database", lambda: db.execute(text("SELECT 1"))),
        await _check("redis", services.redis.ping),
        await _check("storage", services.managed.bucket.check),
    ]
    return InstanceHealthOut(version=__version__, checks=checks)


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
