import random
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import and_, case, func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from framevory.common.clock import utcnow
from framevory.common.errors import ConflictError, NotFoundError
from framevory.common.ids import uuid7
from framevory.jobs.models import ACTIVE_STATES, Job, JobState

FINISHED_STATES = (JobState.SUCCEEDED, JobState.FAILED, JobState.CANCELLED)
DISPATCH_LEASE = timedelta(seconds=60)
BACKOFF_BASE_SECONDS = 15
BACKOFF_CAP_SECONDS = 3600


@dataclass(frozen=True)
class JobRequest:
    """A job to run once per idempotency key while it is active."""

    kind: str
    queue: str
    idempotency_key: str
    tenant_id: UUID | None
    payload: dict[str, Any] = field(default_factory=dict)
    max_attempts: int = 5
    delay: timedelta = timedelta(0)


@dataclass(frozen=True)
class DueJob:
    """A job id to publish to its queue."""

    id: UUID
    queue: str


def retry_delay(attempt: int) -> timedelta:
    """Return an exponential backoff with jitter for the given attempt number."""
    ceiling = min(BACKOFF_CAP_SECONDS, BACKOFF_BASE_SECONDS * 2 ** max(attempt - 1, 0))
    return timedelta(seconds=ceiling / 2 + random.uniform(0, ceiling / 2))  # noqa: S311


class JobQueue:
    """Durable job state in PostgreSQL; Celery only carries job ids."""

    async def enqueue(self, db: AsyncSession, request: JobRequest) -> UUID | None:
        """Add a pending job or restart a finished one; return None when it is still active."""
        statement = (
            insert(Job)
            .values(
                id=uuid7(),
                tenant_id=request.tenant_id,
                kind=request.kind,
                queue=request.queue,
                payload=request.payload,
                idempotency_key=request.idempotency_key,
                state=JobState.PENDING,
                max_attempts=request.max_attempts,
                run_after=func.now() + request.delay,
            )
            .on_conflict_do_update(
                index_elements=[Job.idempotency_key],
                set_={
                    "state": JobState.PENDING,
                    "attempt": 0,
                    "payload": request.payload,
                    "run_after": func.now() + request.delay,
                    "lease_until": None,
                    "error_code": None,
                    "finished_at": None,
                },
                where=Job.state.in_(FINISHED_STATES),
            )
            .returning(Job.id)
        )
        return (await db.execute(statement)).scalar_one_or_none()

    async def take_due(self, db: AsyncSession, limit: int = 100) -> Sequence[DueJob]:
        """Reserve due jobs for publishing and recover jobs whose worker stopped."""
        await db.execute(
            update(Job)
            .where(Job.state == JobState.RUNNING, Job.lease_until < func.now())
            .values(
                state=case(
                    (Job.attempt >= Job.max_attempts, JobState.FAILED), else_=JobState.RETRY_WAIT
                ),
                error_code="lease_expired",
                lease_until=None,
                run_after=func.now(),
                finished_at=case((Job.attempt >= Job.max_attempts, func.now()), else_=None),
            )
        )
        due = (
            select(Job.id)
            .where(
                Job.state.in_((JobState.PENDING, JobState.RETRY_WAIT)),
                Job.run_after <= func.now(),
                (Job.lease_until.is_(None)) | (Job.lease_until < func.now()),
            )
            .order_by(Job.run_after)
            .limit(limit)
            .with_for_update(skip_locked=True)
        )
        rows = await db.execute(
            update(Job)
            .where(Job.id.in_(due.scalar_subquery()))
            .values(lease_until=func.now() + DISPATCH_LEASE)
            .returning(Job.id, Job.queue)
        )
        return [DueJob(job_id, queue) for job_id, queue in rows]

    async def claim(self, db: AsyncSession, job_id: UUID, lease: timedelta) -> Job | None:
        """Start a job unless another worker already did; returns the running job."""
        return (
            await db.scalars(
                update(Job)
                .where(Job.id == job_id, Job.state.in_((JobState.PENDING, JobState.RETRY_WAIT)))
                .values(
                    state=JobState.RUNNING,
                    attempt=Job.attempt + 1,
                    lease_until=func.now() + lease,
                )
                .returning(Job)
            )
        ).one_or_none()

    async def heartbeat(self, db: AsyncSession, job_id: UUID, lease: timedelta) -> bool:
        """Extend the lease of a running job; False when it was cancelled or taken back."""
        rows = await db.execute(
            update(Job)
            .where(Job.id == job_id, Job.state == JobState.RUNNING)
            .values(lease_until=func.now() + lease)
            .returning(Job.id)
        )
        return rows.first() is not None

    async def succeed(self, db: AsyncSession, job_id: UUID) -> None:
        """Mark a running job as done."""
        await db.execute(
            update(Job)
            .where(Job.id == job_id, Job.state == JobState.RUNNING)
            .values(
                state=JobState.SUCCEEDED,
                lease_until=None,
                error_code=None,
                finished_at=func.now(),
            )
        )

    async def fail(
        self, db: AsyncSession, job: Job, error_code: str, *, permanent: bool, now: datetime
    ) -> None:
        """Schedule a retry, or fail for good after a permanent error or the last attempt."""
        final = permanent or job.attempt >= job.max_attempts
        await db.execute(
            update(Job)
            .where(Job.id == job.id, Job.state == JobState.RUNNING)
            .values(
                state=JobState.FAILED if final else JobState.RETRY_WAIT,
                error_code=error_code,
                lease_until=None,
                run_after=now if final else now + retry_delay(job.attempt),
                finished_at=now if final else None,
            )
        )

    async def list_for_tenant(
        self, db: AsyncSession, tenant_id: UUID, *, limit: int, before: UUID | None = None
    ) -> Sequence[Job]:
        """Return an organization's jobs, newest first before a cursor."""
        statement = (
            select(Job).where(Job.tenant_id == tenant_id).order_by(Job.id.desc()).limit(limit)
        )
        if before is not None:
            statement = statement.where(Job.id < before)
        return (await db.scalars(statement)).all()

    async def retry(self, db: AsyncSession, tenant_id: UUID, job_id: UUID) -> Job:
        """Run a failed job of an organization again."""
        job = await db.scalar(select(Job).where(and_(Job.id == job_id, Job.tenant_id == tenant_id)))
        if job is None:
            raise NotFoundError("Job not found")
        if job.state not in (JobState.FAILED, JobState.CANCELLED):
            raise ConflictError("Only failed jobs can be retried", code="job_not_failed")
        job.state = JobState.PENDING
        job.attempt = 0
        job.error_code = None
        job.finished_at = None
        job.lease_until = None
        job.run_after = utcnow()
        return job

    async def cancel(self, db: AsyncSession, tenant_id: UUID, job_id: UUID) -> Job:
        """Stop a waiting or running job of an organization; a running one stops soon after."""
        job = await db.scalar(
            select(Job).where(Job.id == job_id, Job.tenant_id == tenant_id).with_for_update()
        )
        if job is None:
            raise NotFoundError("Job not found")
        if job.state not in ACTIVE_STATES:
            raise ConflictError(
                "Only waiting or running jobs can be cancelled", code="job_not_active"
            )
        job.state = JobState.CANCELLED
        job.error_code = "cancelled"
        job.lease_until = None
        job.finished_at = utcnow()
        return job
