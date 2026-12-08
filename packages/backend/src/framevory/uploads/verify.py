import hashlib
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from framevory.assets.models import Asset, AssetStatus
from framevory.audit.models import AuditResult
from framevory.audit.service import AuditEntry, AuditLog
from framevory.common.clock import utcnow
from framevory.common.ids import uuid7
from framevory.db.context import set_worker_context
from framevory.jobs.models import Job
from framevory.jobs.runner import LeaseKeeper
from framevory.jobs.service import JobQueue
from framevory.media.formats import VIDEO_MEDIA_TYPES
from framevory.media.jobs import index_job
from framevory.storage.managed import ManagedStore
from framevory.storage.sniff import SNIFF_BYTES, sniff_media_type
from framevory.uploads.models import Upload, UploadStatus


class UploadVerifier:
    """Check an assembled upload against its declared size, SHA-256 and media type."""

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        managed: ManagedStore,
        jobs: JobQueue,
        audit: AuditLog,
    ) -> None:
        self._session_factory = session_factory
        self._managed = managed
        self._jobs = jobs
        self._audit = audit

    async def __call__(self, job: Job) -> None:
        """Turn a verified upload into an asset; delete the object of a failed one."""
        tenant_id = job.tenant_id
        if tenant_id is None:
            return
        upload_id = UUID(job.payload["upload_id"])
        async with self._session_factory() as db, db.begin():
            await set_worker_context(db, tenant_id)
            upload = await db.get(Upload, upload_id)
            if upload is None or upload.status != UploadStatus.VERIFYING:
                return
            expected_size, expected_digest = upload.size, upload.sha256
        key = self._managed.upload_key(tenant_id, upload_id)
        lease = LeaseKeeper(self._session_factory, self._jobs, job.id)
        hasher = hashlib.sha256()
        size = 0
        head = b""
        async for chunk in self._managed.bucket.stream(key):
            hasher.update(chunk)
            size += len(chunk)
            if len(head) < SNIFF_BYTES:
                head += chunk[: SNIFF_BYTES - len(head)]
            await lease.beat()
        media_type = sniff_media_type(head)
        failure = None
        if size != expected_size or hasher.digest() != expected_digest:
            failure = "checksum_mismatch"
        elif media_type is None:
            failure = "unsupported_media_type"
        if failure is not None:
            await self._managed.bucket.delete(key)
        async with self._session_factory() as db, db.begin():
            await set_worker_context(db, tenant_id)
            upload = await db.get(Upload, upload_id, with_for_update=True)
            if upload is None or upload.status != UploadStatus.VERIFYING:
                return
            if failure is None and media_type is not None:
                await self._accept(db, upload, media_type)
            else:
                upload.status = UploadStatus.FAILED
                upload.error_code = failure
            await self._audit.record(
                db,
                AuditEntry(
                    "upload.verify",
                    AuditResult.SUCCESS if failure is None else AuditResult.FAILURE,
                    tenant_id=tenant_id,
                    actor_user_id=upload.created_by,
                    target_type="upload",
                    target_id=str(upload_id),
                    details={"reason": failure} if failure else {},
                ),
            )

    async def _accept(self, db: AsyncSession, upload: Upload, media_type: str) -> None:
        """Register the verified file as a pending asset and queue its indexing."""
        asset = Asset(
            id=uuid7(),
            tenant_id=upload.tenant_id,
            source_id=upload.source_id,
            external_id=self._managed.upload_external_id(upload.id),
            version=upload.sha256.hex(),
            name=upload.name,
            media_type=media_type,
            size=upload.size,
            sha256=upload.sha256,
            status=AssetStatus.PENDING,
            created_by=upload.created_by,
        )
        db.add(asset)
        if media_type not in VIDEO_MEDIA_TYPES:
            await self._jobs.enqueue(db, index_job(asset.tenant_id, asset.id, asset.version))
        upload.status = UploadStatus.COMPLETED
        upload.asset_id = asset.id
        upload.completed_at = utcnow()
