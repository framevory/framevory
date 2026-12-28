import asyncio
from collections.abc import Callable
from datetime import datetime, timedelta
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from framevory import __version__
from framevory.audit.models import AuditResult
from framevory.audit.service import AuditEntry, AuditLog
from framevory.common.clock import utcnow
from framevory.db.context import set_worker_context
from framevory.jobs.handlers import maintenance_job
from framevory.jobs.service import JobQueue
from framevory.updates.host import HostFolder, HostStatus
from framevory.updates.models import (
    ACTIVE_STATES,
    LatestRelease,
    UpdateRun,
    UpdateState,
    UpdateTrigger,
)
from framevory.updates.releases import CHECK_KIND
from framevory.updates.runs import active_run, lock_runs, stopping_failure, timed_out
from framevory.updates.settings import SINGLE_ROW, SessionFactory, UpdateSettingsLoader
from framevory.updates.versions import is_newer

CHECK_INTERVAL = timedelta(hours=24)
RETRY_INTERVAL = timedelta(hours=6)
CHECK_GAP = timedelta(hours=1)


class UpdateAgent:
    """Pass updates to the server, read their results and start the automatic ones."""

    def __init__(
        self,
        session_factory: SessionFactory,
        jobs: JobQueue,
        audit: AuditLog,
        folder: HostFolder,
        settings: UpdateSettingsLoader,
        *,
        version: str = __version__,
        clock: Callable[[], datetime] = utcnow,
    ) -> None:
        self._session_factory = session_factory
        self._jobs = jobs
        self._audit = audit
        self._folder = folder
        self._settings = settings
        self._version = version
        self._clock = clock
        self._imported: HostStatus | None = None
        self._sent: UUID | None = None
        self._next_check: datetime | None = None

    async def tick(self) -> None:
        """Do what is due now, in one transaction."""
        available = await asyncio.to_thread(lambda: self._folder.available)
        status = await asyncio.to_thread(self._folder.status) if available else None
        async with self._session_factory() as db, db.begin():
            await set_worker_context(db)
            await self._queue_check(db)
            if status is not None and status != self._imported:
                await self._import(db, status)
            await self._close_silent_runs(db)
            if available:
                await self._start_automatic(db)
                request = await self._unsent(db)
            else:
                request = None
        self._imported = status
        if request is not None:
            await asyncio.to_thread(self._folder.send, request)
            self._sent = request.id

    async def _queue_check(self, db: AsyncSession) -> None:
        """Queue the check for a new version once a day, and sooner after a failed one."""
        now = self._clock()
        if self._next_check is not None and now < self._next_check:
            return
        if not (await self._settings.read(db)).check:
            return
        known = await db.get(LatestRelease, SINGLE_ROW)
        if known is not None:
            interval = RETRY_INTERVAL if known.error_code else CHECK_INTERVAL
            if now < known.checked_at + interval:
                return
        self._next_check = now + CHECK_GAP
        await self._jobs.enqueue(db, maintenance_job(CHECK_KIND))

    async def _import(self, db: AsyncSession, status: HostStatus) -> None:
        """Copy the status of the server to the history; the audit log gets each result once."""
        run = await db.get(UpdateRun, status.id, with_for_update=True)
        if run is None:
            run = UpdateRun(
                id=status.id,
                trigger=status.trigger,
                from_version=status.from_version,
                to_version=status.to_version,
                created_at=status.started_at,
            )
            db.add(run)
        elif (run.state, run.step) == (status.state, status.step):
            return
        run.state, run.step, run.updated_at = status.state, status.step, status.updated_at
        if status.state == UpdateState.RUNNING:
            run.finished_at = None
            return
        run.finished_at = status.updated_at
        await self._record_result(db, run)

    async def _close_silent_runs(self, db: AsyncSession) -> None:
        """Mark updates as failed when the server gives no sign of them."""
        now = self._clock()
        runs = await db.scalars(
            select(UpdateRun).where(UpdateRun.state.in_(ACTIVE_STATES)).with_for_update()
        )
        for run in runs:
            if (reason := timed_out(run, now)) is not None:
                run.state, run.step, run.finished_at = UpdateState.FAILED, reason, now
                await self._record_result(db, run)

    async def _start_automatic(self, db: AsyncSession) -> None:
        """Request the newest version at the selected hour, unless an automatic update failed."""
        settings = await self._settings.read(db)
        now = self._clock()
        if not settings.automatic or now.astimezone(settings.zone).hour != settings.hour:
            return
        release = await db.get(LatestRelease, SINGLE_ROW)
        if release is None or not release.version or not is_newer(release.version, self._version):
            return
        await lock_runs(db)
        if await active_run(db, now) or await stopping_failure(db, self._version):
            return
        run = UpdateRun(
            trigger=UpdateTrigger.AUTOMATIC,
            from_version=self._version,
            to_version=release.version,
            created_at=now,
            updated_at=now,
        )
        db.add(run)
        await self._record(db, "updates.automatic", AuditResult.SUCCESS, run)

    async def _unsent(self, db: AsyncSession) -> UpdateRun | None:
        """Return the update that the server does not know yet."""
        run = await active_run(db, self._clock())
        if run is None or run.state != UpdateState.REQUESTED or run.id == self._sent:
            return None
        return run

    async def _record_result(self, db: AsyncSession, run: UpdateRun) -> None:
        """Audit how an update ended."""
        succeeded = run.state == UpdateState.SUCCEEDED
        await self._record(
            db, "updates.finish", AuditResult.SUCCESS if succeeded else AuditResult.FAILURE, run
        )

    async def _record(
        self, db: AsyncSession, action: str, result: AuditResult, run: UpdateRun
    ) -> None:
        """Audit a start or a result, with the versions and the step."""
        details = {"from": run.from_version, "to": run.to_version, "trigger": str(run.trigger)}
        if result is AuditResult.FAILURE:
            details["step"] = str(run.step)
        await self._audit.record(
            db,
            AuditEntry(
                action=action,
                result=result,
                target_type="update",
                target_id=str(run.id),
                details=details,
            ),
        )
