from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query

from framevory.jobs.models import Job, JobState
from framevory.orgs.models import Role
from framevory_api.deps import Db, Member, ServicesDep
from framevory_api.storage_schemas import JobOut, JobPage

router = APIRouter(prefix="/orgs/{org_id}/jobs", tags=["jobs"])


def _job_out(job: Job) -> JobOut:
    """Describe a job without its payload."""
    return JobOut(
        id=job.id,
        kind=job.kind,
        state=JobState(job.state),
        attempt=job.attempt,
        max_attempts=job.max_attempts,
        error_code=job.error_code,
        created_at=job.created_at,
        updated_at=job.updated_at,
        finished_at=job.finished_at,
    )


@router.get("")
async def list_jobs(
    access: Member,
    services: ServicesDep,
    db: Db,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    cursor: UUID | None = None,
) -> JobPage:
    """List the organization's background jobs, newest first; admins only."""
    access.require(Role.ADMIN)
    jobs = await services.jobs.list_for_tenant(db, access.tenant_id, limit=limit + 1, before=cursor)
    page = jobs[:limit]
    return JobPage(
        items=[_job_out(job) for job in page],
        next_cursor=page[-1].id if len(jobs) > limit else None,
    )


@router.post("/{job_id}/retry")
async def retry_job(job_id: UUID, access: Member, services: ServicesDep, db: Db) -> JobOut:
    """Run a failed job again; admins only."""
    access.require(Role.ADMIN)
    job = await services.jobs.retry(db, access.tenant_id, job_id)
    await db.flush()
    await db.refresh(job)
    return _job_out(job)


@router.post("/{job_id}/cancel")
async def cancel_job(job_id: UUID, access: Member, services: ServicesDep, db: Db) -> JobOut:
    """Stop a waiting or running job; admins only."""
    access.require(Role.ADMIN)
    job = await services.jobs.cancel(db, access.tenant_id, job_id)
    await services.media.job_cancelled(db, job)
    await db.flush()
    await db.refresh(job)
    return _job_out(job)
