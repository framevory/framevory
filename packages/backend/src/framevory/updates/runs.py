from datetime import datetime, timedelta

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from framevory.updates.models import (
    ACTIVE_STATES,
    UpdateRun,
    UpdateState,
    UpdateStep,
    UpdateTrigger,
)

RUNS_LOCK_KEY = 7_270_010  # arbitrary advisory lock id reserved for starts of updates
ANSWER_TIMEOUT = timedelta(minutes=2)
RUN_TIMEOUT = timedelta(hours=6)


async def lock_runs(db: AsyncSession) -> None:
    """Let one transaction at a time start an update."""
    await db.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": RUNS_LOCK_KEY})


def timed_out(run: UpdateRun, now: datetime) -> UpdateStep | None:
    """Return why a run counts as failed when the server gives no sign, or None."""
    if run.state == UpdateState.REQUESTED and now - run.created_at > ANSWER_TIMEOUT:
        return UpdateStep.REQUEST
    if run.state == UpdateState.RUNNING and now - run.updated_at > RUN_TIMEOUT:
        return UpdateStep.INTERRUPTED
    return None


async def active_run(db: AsyncSession, now: datetime) -> UpdateRun | None:
    """Return the update that is requested or runs."""
    runs = await db.scalars(
        select(UpdateRun)
        .where(UpdateRun.state.in_(ACTIVE_STATES))
        .order_by(UpdateRun.created_at.desc())
    )
    return next((run for run in runs if timed_out(run, now) is None), None)


async def stopping_failure(db: AsyncSession, current: str) -> UpdateRun | None:
    """Return the failed automatic update that stops all others.

    A later update that succeeded, or another installed version, ends the stop.
    """
    failed = await db.scalar(
        select(UpdateRun)
        .where(UpdateRun.trigger == UpdateTrigger.AUTOMATIC, UpdateRun.state == UpdateState.FAILED)
        .order_by(UpdateRun.created_at.desc())
        .limit(1)
    )
    if failed is None or failed.from_version != current:
        return None
    repaired = await db.scalar(
        select(UpdateRun.id)
        .where(UpdateRun.state == UpdateState.SUCCEEDED, UpdateRun.created_at > failed.created_at)
        .limit(1)
    )
    return failed if repaired is None else None
