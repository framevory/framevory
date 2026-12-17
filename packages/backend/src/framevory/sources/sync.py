from collections.abc import Sequence
from uuid import UUID

from sqlalchemy import Boolean, Row, func, literal_column, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from framevory.assets.models import Asset, AssetStatus
from framevory.common.errors import InvalidInputError, NotFoundError
from framevory.common.ids import uuid7
from framevory.db.context import set_worker_context
from framevory.jobs.models import Job
from framevory.jobs.runner import LeaseKeeper, PermanentJobError
from framevory.jobs.service import JobQueue
from framevory.media.jobs import index_job
from framevory.orgs.access import is_suspended
from framevory.sources.cloud_sync import CloudSyncer
from framevory.sources.models import CLOUD_KINDS, Source, SourceKind, SourceStatus, SyncRun
from framevory.sources.runs import close_run, current_run, record_failure
from framevory.sources.service import SourceService
from framevory.storage.media_types import media_type_for
from framevory.storage.ports import ObjectInfo, StorageUnavailableError

BATCH_SIZE = 500


class SourceSyncer:
    """Scan a source and update its asset records; the scan resumes after a failure."""

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        sources: SourceService,
        jobs: JobQueue,
        cloud: CloudSyncer,
    ) -> None:
        self._session_factory = session_factory
        self._sources = sources
        self._jobs = jobs
        self._cloud = cloud

    async def __call__(self, job: Job) -> None:
        """Run or resume a scan of the source named in the job."""
        tenant_id = job.tenant_id
        if tenant_id is None:
            return
        async with self._session_factory() as db, db.begin():
            await set_worker_context(db, tenant_id)
            source = await db.get(Source, UUID(job.payload["source_id"]))
            suspended = await is_suspended(db, tenant_id)
        if (
            suspended
            or source is None
            or source.kind == SourceKind.MANAGED
            or source.status == SourceStatus.PAUSED
        ):
            return
        if source.kind in CLOUD_KINDS:
            await self._cloud.sync(job, source)
        else:
            await self._scan(job, source)

    async def _scan(self, job: Job, source: Source) -> None:
        """List a folder or bucket in name order from the position of the unfinished run."""
        tenant_id, source_id = source.tenant_id, source.id
        async with self._session_factory() as db, db.begin():
            await set_worker_context(db, tenant_id)
            slug = await self._sources.org_slug(db, tenant_id)
            run = await current_run(db, source)
            run_id, cursor = run.id, run.cursor
        lease = LeaseKeeper(self._session_factory, self._jobs, job.id)
        try:
            async with self._sources.open_reader(source, slug) as reader:
                batch: list[ObjectInfo] = []
                async for info in reader.iter_objects(cursor):
                    batch.append(info)
                    if len(batch) >= BATCH_SIZE:
                        await self._store(tenant_id, source_id, run_id, batch)
                        batch = []
                        await lease.beat()
                if batch:
                    await self._store(tenant_id, source_id, run_id, batch)
        except StorageUnavailableError as exc:
            await record_failure(
                self._session_factory, tenant_id, source_id, run_id, exc.code, final=False
            )
            raise
        except (InvalidInputError, NotFoundError) as exc:
            await record_failure(
                self._session_factory, tenant_id, source_id, run_id, exc.code, final=True
            )
            raise PermanentJobError(exc.code) from exc
        await self._finish(tenant_id, source_id, run_id)

    async def _store(
        self, tenant_id: UUID, source_id: UUID, run_id: UUID, batch: Sequence[ObjectInfo]
    ) -> None:
        """Insert new files, queue new and changed ones for indexing and record the position."""
        rows = [
            {
                "id": uuid7(),
                "tenant_id": tenant_id,
                "source_id": source_id,
                "external_id": info.external_id,
                "version": info.version,
                "name": info.name,
                "media_type": media_type_for(info.name),
                "size": info.size,
                "modified_at": info.modified_at,
                "status": AssetStatus.PENDING,
            }
            for info in batch
        ]
        statement = insert(Asset).values(rows)
        upsert = statement.on_conflict_do_update(
            index_elements=[Asset.tenant_id, Asset.source_id, Asset.external_id],
            set_={
                "version": statement.excluded.version,
                "name": statement.excluded.name,
                "media_type": statement.excluded.media_type,
                "size": statement.excluded.size,
                "modified_at": statement.excluded.modified_at,
                "sha256": None,
                "status": AssetStatus.PENDING,
                "error_code": None,
            },
            where=(Asset.version != statement.excluded.version)
            | (Asset.status == AssetStatus.MISSING),
        )
        async with self._session_factory() as db, db.begin():
            await set_worker_context(db, tenant_id)
            changed: Sequence[Row[UUID, str, str | None, bool]] = (
                await db.execute(
                    upsert.returning(
                        Asset.id,
                        Asset.version,
                        Asset.media_type,
                        literal_column("xmax = 0", Boolean),
                    )
                )
            ).all()
            for asset_id, version, media_type, _ in changed:
                if media_type is not None:
                    await self._jobs.enqueue(db, index_job(tenant_id, asset_id, version))
            await db.execute(
                update(Asset)
                .where(
                    Asset.tenant_id == tenant_id,
                    Asset.source_id == source_id,
                    Asset.external_id.in_([info.external_id for info in batch]),
                )
                .values(last_seen_at=func.now())
            )
            added = sum(1 for *_, inserted in changed if inserted)
            await db.execute(
                update(SyncRun)
                .where(SyncRun.id == run_id)
                .values(
                    cursor=batch[-1].external_id,
                    seen=SyncRun.seen + len(batch),
                    added=SyncRun.added + added,
                    updated=SyncRun.updated + len(changed) - added,
                )
            )

    async def _finish(self, tenant_id: UUID, source_id: UUID, run_id: UUID) -> None:
        """Mark unseen files missing, queue files still waiting for indexing and close the run."""
        async with self._session_factory() as db, db.begin():
            await set_worker_context(db, tenant_id)
            run = await db.get(SyncRun, run_id)
            if run is None:
                return
            missing = await db.execute(
                update(Asset)
                .where(
                    Asset.tenant_id == tenant_id,
                    Asset.source_id == source_id,
                    Asset.last_seen_at < run.started_at,
                    Asset.status.not_in((AssetStatus.MISSING, AssetStatus.DELETED)),
                )
                .values(status=AssetStatus.MISSING)
                .returning(Asset.id)
            )
            run.missing = len(missing.all())
            await close_run(db, self._jobs, run)
