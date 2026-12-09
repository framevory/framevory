from uuid import UUID

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from framevory.common.clock import utcnow
from framevory.common.ids import uuid7
from framevory.db.context import set_worker_context
from framevory.jobs.service import JobQueue
from framevory.media.queueing import enqueue_unindexed
from framevory.sources.models import Source, SourceStatus, SyncRun


async def current_run(db: AsyncSession, source: Source) -> SyncRun:
    """Return the unfinished run of a source or start a new one."""
    run = await db.scalar(
        select(SyncRun)
        .where(SyncRun.source_id == source.id, SyncRun.status == "running")
        .order_by(SyncRun.started_at.desc())
        .limit(1)
    )
    if run is None:
        run = SyncRun(id=uuid7(), tenant_id=source.tenant_id, source_id=source.id)
        db.add(run)
        await db.flush()
    return run


async def close_run(db: AsyncSession, jobs: JobQueue, run: SyncRun) -> None:
    """Queue files still waiting for indexing, close the run and clear the source error."""
    await enqueue_unindexed(db, jobs, run.tenant_id, source_id=run.source_id)
    run.status = "succeeded"
    run.finished_at = utcnow()
    source = await db.get(Source, run.source_id)
    if source is not None:
        source.last_sync_at = utcnow()
        source.last_error_code = None
        if source.status == SourceStatus.ERROR:
            source.status = SourceStatus.ACTIVE


async def record_failure(
    session_factory: async_sessionmaker[AsyncSession],
    tenant_id: UUID,
    source_id: UUID,
    run_id: UUID,
    code: str,
    *,
    final: bool,
) -> None:
    """Record a scan failure on the source; a final failure also closes the run."""
    async with session_factory() as db, db.begin():
        await set_worker_context(db, tenant_id)
        source = await db.get(Source, source_id)
        if source is not None:
            source.last_error_code = code
            if source.status != SourceStatus.PAUSED:
                source.status = SourceStatus.ERROR
        if final:
            await db.execute(
                update(SyncRun)
                .where(SyncRun.id == run_id)
                .values(status="failed", error_code=code, finished_at=func.now())
            )
