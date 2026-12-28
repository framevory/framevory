import asyncio
import contextlib
import logging
import signal
import time
from collections.abc import Callable

from celery import Celery
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from framevory.audit.service import AuditLog
from framevory.config.loader import config_path_from_env, load_config
from framevory.config.secrets import SecretResolver
from framevory.config.urls import redis_url
from framevory.db.context import set_worker_context
from framevory.db.engine import create_engine, database_url, session_factory
from framevory.jobs.handlers import maintenance_job
from framevory.jobs.service import DueJob, JobQueue
from framevory.updates.agent import UpdateAgent
from framevory.updates.host import HostFolder
from framevory.updates.settings import UpdateSettingsLoader
from framevory_worker.celery_app import RUN_JOB_TASK, create_celery

logger = logging.getLogger("framevory.scheduler")

POLL_SECONDS = 1.0
UPDATE_SECONDS = 2.0
RECURRING = (
    ("uploads.cleanup", 15 * 60),
    ("sources.schedule", 5 * 60),
    ("assets.purge", 6 * 3600),
    ("assistant.purge", 6 * 3600),
    ("events.suggest", 6 * 3600),
    ("usage.snapshot", 3600),
    ("exports.expire", 3600),
)

Publish = Callable[[DueJob], None]


def celery_publisher(app: Celery) -> Publish:
    """Publish job ids to their Celery queues."""

    def publish(job: DueJob) -> None:
        app.send_task(RUN_JOB_TASK, args=[str(job.id)], queue=job.queue)

    return publish


class Scheduler:
    """Publish due jobs and queue recurring maintenance."""

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        jobs: JobQueue,
        publish: Publish,
    ) -> None:
        self._session_factory = session_factory
        self._jobs = jobs
        self._publish = publish
        self._next_run = dict.fromkeys((kind for kind, _ in RECURRING), 0.0)

    async def tick(self) -> int:
        """Queue due maintenance, then publish every due job; returns how many were sent."""
        now = time.monotonic()
        async with self._session_factory() as db, db.begin():
            await set_worker_context(db)
            for kind, interval in RECURRING:
                if now >= self._next_run[kind]:
                    await self._jobs.enqueue(db, maintenance_job(kind))
                    self._next_run[kind] = now + interval
            due = await self._jobs.take_due(db)
        for job in due:
            await asyncio.to_thread(self._publish, job)
        return len(due)


async def follow_updates(agent: UpdateAgent, stop: asyncio.Event) -> None:
    """Let the update agent act every few seconds until stopped."""
    while not stop.is_set():
        try:
            await agent.tick()
        except Exception as exc:
            logger.warning("Update step failed: %s", type(exc).__name__)
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(stop.wait(), UPDATE_SECONDS)


async def run_forever(stop: asyncio.Event) -> None:
    """Run the scheduler until stopped."""
    config = load_config(config_path_from_env())
    secrets = SecretResolver()
    engine = create_engine(database_url(config.database, secrets), pool_size=2)
    factory, jobs = session_factory(engine), JobQueue()
    scheduler = Scheduler(
        factory, jobs, celery_publisher(create_celery(redis_url(config.redis, secrets)))
    )
    agent = UpdateAgent(
        factory,
        jobs,
        AuditLog(factory),
        HostFolder.from_env(),
        UpdateSettingsLoader(config.updates),
    )
    updates = asyncio.create_task(follow_updates(agent, stop))
    try:
        while not stop.is_set():
            try:
                sent = await scheduler.tick()
            except Exception as exc:
                logger.warning("Scheduler tick failed: %s", type(exc).__name__)
                sent = 0
            if sent == 0:
                with contextlib.suppress(TimeoutError):
                    await asyncio.wait_for(stop.wait(), POLL_SECONDS)
    finally:
        await updates
        await engine.dispose()


def main() -> None:
    """Entry point of the scheduler container."""
    logging.basicConfig(level=logging.INFO)

    async def run() -> None:
        stop = asyncio.Event()
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGTERM, signal.SIGINT):
            loop.add_signal_handler(sig, stop.set)
        await run_forever(stop)

    asyncio.run(run())


if __name__ == "__main__":
    main()
