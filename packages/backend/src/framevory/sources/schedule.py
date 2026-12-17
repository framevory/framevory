from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from framevory.db.context import set_worker_context
from framevory.jobs.models import Job
from framevory.jobs.service import JobQueue
from framevory.sources.service import sync_job

BATCH_SIZE = 200
_DUE_SOURCES = text(
    "SELECT tenant_id, source_id FROM due_source_refs(make_interval(mins => :minutes), :max_rows)"
)


class SourceScheduler:
    """Queue scans of sources not scanned within the sync interval; 0 minutes turns it off."""

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        jobs: JobQueue,
        interval_minutes: int,
    ) -> None:
        self._session_factory = session_factory
        self._jobs = jobs
        self._minutes = interval_minutes

    async def __call__(self, job: Job) -> None:
        """Queue one batch of due scans."""
        if self._minutes == 0:
            return
        async with self._session_factory() as db, db.begin():
            await set_worker_context(db)
            refs = (
                await db.execute(_DUE_SOURCES, {"minutes": self._minutes, "max_rows": BATCH_SIZE})
            ).all()
            for tenant_id, source_id in refs:
                await self._jobs.enqueue(db, sync_job(tenant_id, source_id))
