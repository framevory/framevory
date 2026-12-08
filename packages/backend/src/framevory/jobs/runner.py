import logging
import time
from collections.abc import Awaitable, Callable, Mapping
from datetime import timedelta
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from framevory.common.clock import utcnow
from framevory.common.errors import DomainError
from framevory.db.context import set_worker_context
from framevory.jobs.models import Job
from framevory.jobs.service import JobQueue

logger = logging.getLogger(__name__)

JobHandler = Callable[[Job], Awaitable[None]]
DEFAULT_LEASE = timedelta(minutes=10)


class PermanentJobError(Exception):
    """A failure that a retry cannot fix."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


class LeaseKeeper:
    """Extend a running job's lease at most once per interval."""

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        jobs: JobQueue,
        job_id: UUID,
        lease: timedelta = DEFAULT_LEASE,
        interval_seconds: float = 60.0,
    ) -> None:
        self._session_factory = session_factory
        self._jobs = jobs
        self._job_id = job_id
        self._lease = lease
        self._interval = interval_seconds
        self._last = time.monotonic()

    async def beat(self) -> None:
        """Extend the lease when the interval has passed."""
        if time.monotonic() - self._last < self._interval:
            return
        async with self._session_factory() as db, db.begin():
            await set_worker_context(db)
            await self._jobs.heartbeat(db, self._job_id, self._lease)
        self._last = time.monotonic()


class JobRunner:
    """Claim a job, run its handler and record the outcome."""

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        jobs: JobQueue,
        handlers: Mapping[str, JobHandler],
        lease: timedelta = DEFAULT_LEASE,
    ) -> None:
        self._session_factory = session_factory
        self._jobs = jobs
        self._handlers = handlers
        self._lease = lease

    async def run(self, job_id: UUID) -> None:
        """Run one job if it is still due; duplicate deliveries do nothing."""
        async with self._session_factory() as db, db.begin():
            await set_worker_context(db)
            job = await self._jobs.claim(db, job_id, self._lease)
        if job is None:
            return
        handler = self._handlers.get(job.kind)
        error: tuple[str, bool] | None = None
        if handler is None:
            error = ("unknown_job_kind", True)
        else:
            try:
                await handler(job)
            except PermanentJobError as exc:
                error = (exc.code, True)
            except DomainError as exc:
                error = (exc.code, False)
            except Exception as exc:
                logger.warning("Job %s of kind %s failed: %s", job.id, job.kind, type(exc).__name__)
                error = ("internal_error", False)
        async with self._session_factory() as db, db.begin():
            await set_worker_context(db)
            if error is None:
                await self._jobs.succeed(db, job.id)
            else:
                await self._jobs.fail(db, job, error[0], permanent=error[1], now=utcnow())
