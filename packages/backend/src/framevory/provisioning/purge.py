import asyncio
import logging
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import exists, func, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from framevory.audit.models import AuditResult
from framevory.audit.service import AuditEntry, AuditLog
from framevory.common.clock import utcnow
from framevory.common.errors import ConflictError, InvalidInputError
from framevory.db.context import set_worker_context
from framevory.jobs.models import ACTIVE_STATES, Job, JobState
from framevory.jobs.runner import PermanentJobError
from framevory.orgs.models import Organization
from framevory.storage.managed import ManagedStore
from framevory.storage.ports import StorageUnavailableError
from framevory.uploads.models import Upload, UploadStatus, UploadStore
from framevory.uploads.stores import UploadStores

logger = logging.getLogger(__name__)

DELETE_BATCH = 500
DELETE_CONCURRENCY = 16
_PURGE = text("SELECT purge_organization(:tenant)")


@dataclass(frozen=True)
class OpenUpload:
    """An unfinished upload whose stored parts must go."""

    id: UUID
    multipart_id: str
    store: UploadStore | None


class OrganizationPurge:
    """Delete an organization that is marked for deletion: its stored objects, then its rows.

    Finished uploads in an external bucket stay there; the bucket belongs to the organization.
    """

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        managed: ManagedStore,
        stores: UploadStores,
        audit: AuditLog,
    ) -> None:
        self._session_factory = session_factory
        self._managed = managed
        self._stores = stores
        self._audit = audit

    async def __call__(self, job: Job) -> None:
        """Purge one organization; retry while its running jobs stop."""
        if job.tenant_id is None:
            raise PermanentJobError("invalid_payload")
        tenant_id = job.tenant_id
        stopped = await self._stop_work(tenant_id, job.id)
        if stopped is None:
            return
        busy, uploads = stopped
        if busy:
            raise ConflictError("The organization still has running jobs", code="organization_busy")
        for upload in uploads:
            await self._abort(tenant_id, upload)
        await self._delete_objects(self._managed.tenant_prefix(tenant_id))
        async with self._session_factory() as db, db.begin():
            await set_worker_context(db)
            if not await db.scalar(_PURGE, {"tenant": tenant_id}):
                return
            await self._audit.record(
                db,
                AuditEntry(
                    "organization.purge",
                    AuditResult.SUCCESS,
                    target_type="organization",
                    target_id=str(tenant_id),
                    details={"slug": str(job.payload.get("slug", ""))},
                ),
            )

    async def _stop_work(
        self, tenant_id: UUID, purge_id: UUID
    ) -> tuple[bool, list[OpenUpload]] | None:
        """Cancel the organization's other jobs; tell whether one still runs, list open uploads.

        Returns None when the organization is already gone.
        """
        async with self._session_factory() as db, db.begin():
            await set_worker_context(db, tenant_id)
            organization = await db.get(Organization, tenant_id)
            if organization is None:
                return None
            if organization.deleted_at is None:
                raise PermanentJobError("organization_not_deleting")
            await db.execute(
                update(Job)
                .where(Job.tenant_id == tenant_id, Job.id != purge_id, Job.state.in_(ACTIVE_STATES))
                .values(state=JobState.CANCELLED, error_code="cancelled", finished_at=utcnow())
            )
            busy = await db.scalar(
                select(
                    exists().where(
                        Job.tenant_id == tenant_id,
                        Job.id != purge_id,
                        Job.state == JobState.CANCELLED,
                        Job.lease_until > func.now(),
                    )
                )
            )
            rows = await db.execute(
                select(Upload.id, Upload.multipart_id, UploadStore)
                .outerjoin(
                    UploadStore,
                    (UploadStore.tenant_id == Upload.tenant_id)
                    & (UploadStore.id == Upload.store_id),
                )
                .where(Upload.tenant_id == tenant_id, Upload.status == UploadStatus.OPEN)
            )
            return bool(busy), [OpenUpload(row[0], row[1], row[2]) for row in rows]

    async def _abort(self, tenant_id: UUID, upload: OpenUpload) -> None:
        """Free the parts of an open upload; an unreachable external bucket keeps them."""
        try:
            async with self._stores.open(tenant_id, upload.store) as area:
                await area.bucket.abort_multipart(area.key(upload.id), upload.multipart_id)
        except (StorageUnavailableError, InvalidInputError) as exc:
            if upload.store is None:
                raise
            logger.warning("The parts of upload %s stay in its bucket: %s", upload.id, exc.code)

    async def _delete_objects(self, prefix: str) -> None:
        """Delete every object under a prefix, one listed batch at a time."""
        bucket = self._managed.bucket
        limit = asyncio.Semaphore(DELETE_CONCURRENCY)

        async def delete(key: str) -> None:
            async with limit:
                await bucket.delete(key)

        while True:
            keys: list[str] = []
            listing = bucket.iter_keys(prefix)
            async for key, _, _, _ in listing:
                keys.append(key)
                if len(keys) >= DELETE_BATCH:
                    break
            await listing.aclose()
            if not keys:
                return
            await asyncio.gather(*(delete(key) for key in keys))
