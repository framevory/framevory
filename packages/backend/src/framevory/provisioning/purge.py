import asyncio
from uuid import UUID

from sqlalchemy import exists, func, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from framevory.audit.models import AuditResult
from framevory.audit.service import AuditEntry, AuditLog
from framevory.common.clock import utcnow
from framevory.common.errors import ConflictError
from framevory.db.context import set_worker_context
from framevory.jobs.models import ACTIVE_STATES, Job, JobState
from framevory.jobs.runner import PermanentJobError
from framevory.orgs.models import Organization
from framevory.storage.managed import ManagedStore
from framevory.uploads.models import Upload, UploadStatus

DELETE_BATCH = 500
DELETE_CONCURRENCY = 16
_PURGE = text("SELECT purge_organization(:tenant)")


class OrganizationPurge:
    """Delete an organization that is marked for deletion: its stored objects, then its rows."""

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        managed: ManagedStore,
        audit: AuditLog,
    ) -> None:
        self._session_factory = session_factory
        self._managed = managed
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
        for upload_id, multipart_id in uploads:
            await self._managed.bucket.abort_multipart(
                self._managed.upload_key(tenant_id, upload_id), multipart_id
            )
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
    ) -> tuple[bool, list[tuple[UUID, str]]] | None:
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
                select(Upload.id, Upload.multipart_id).where(
                    Upload.tenant_id == tenant_id, Upload.status == UploadStatus.OPEN
                )
            )
            return bool(busy), [(row[0], row[1]) for row in rows]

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
