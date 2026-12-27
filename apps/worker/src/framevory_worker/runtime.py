import asyncio
import os
from contextlib import AsyncExitStack
from uuid import UUID

import httpx
from redis.asyncio import Redis

from framevory.ai.wiring import build_ai_services
from framevory.audit.service import AuditLog
from framevory.common.crypto import SecretBox
from framevory.config.loader import config_path_from_env, load_config
from framevory.config.schema import FramevoryConfig
from framevory.config.secrets import SecretResolver
from framevory.config.urls import redis_url
from framevory.connectors.apps import ConnectorApps
from framevory.connectors.service import Connectors
from framevory.db.engine import create_engine, database_url, session_factory
from framevory.jobs.handlers import HandlerContext, build_handlers
from framevory.jobs.runner import JobRunner
from framevory.jobs.service import JobQueue
from framevory.quotas.service import QuotaService
from framevory.sources.service import SourceService
from framevory.storage.managed import open_managed_store
from framevory.uploads.stores import UploadStores


class WorkerRuntime:
    """Per-process event loop, connections and job handlers of a Celery worker."""

    def __init__(self, config: FramevoryConfig, secrets: SecretResolver) -> None:
        self._loop = asyncio.Runner()
        self._stack = AsyncExitStack()
        self._job_runner = self._loop.run(self._start(config, secrets))

    async def _start(self, config: FramevoryConfig, secrets: SecretResolver) -> JobRunner:
        """Open storage, the database, Redis and the AI gateway, and wire the job handlers."""
        managed = await self._stack.enter_async_context(
            open_managed_store(config.storage.managed, secrets)
        )
        engine = create_engine(database_url(config.database, secrets), pool_size=2)
        self._stack.push_async_callback(engine.dispose)
        factory = session_factory(engine)
        audit = AuditLog(factory)
        jobs = JobQueue()
        box = SecretBox(secrets.resolve(config.security.secret_key_ref).get_secret_value().encode())
        redis = Redis.from_url(redis_url(config.redis, secrets))
        self._stack.push_async_callback(redis.aclose)
        http = await self._stack.enter_async_context(
            httpx.AsyncClient(timeout=10.0, follow_redirects=False)
        )
        apps = ConnectorApps(config.connectors, secrets, box, factory, audit)
        connectors = Connectors(config.connectors, apps, box, http, factory)
        stores = UploadStores(config.storage, managed, box, factory)
        sources = SourceService(config.storage, box, stores, jobs, audit, connectors)
        quotas = QuotaService(audit)
        ai = build_ai_services(config.ai, secrets, box, factory, audit, redis, http, quotas)
        context = HandlerContext(
            factory, config, managed, stores, sources, jobs, audit, ai, connectors, quotas, http
        )
        return JobRunner(factory, jobs, build_handlers(context))

    def run_job(self, job_id: UUID) -> None:
        """Run one job to completion on this process's event loop."""
        self._loop.run(self._job_runner.run(job_id))

    def close(self) -> None:
        """Release connections and stop the event loop."""
        self._loop.run(self._stack.aclose())
        self._loop.close()


_runtimes: dict[int, WorkerRuntime] = {}


def current_runtime() -> WorkerRuntime:
    """Return the runtime of this process, created on first use after the fork."""
    pid = os.getpid()
    if pid not in _runtimes:
        _runtimes[pid] = WorkerRuntime(load_config(config_path_from_env()), SecretResolver())
    return _runtimes[pid]
