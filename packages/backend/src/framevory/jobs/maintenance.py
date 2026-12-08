from datetime import timedelta
from uuid import UUID

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from framevory.assets.models import Asset, AssetStatus
from framevory.db.context import set_worker_context
from framevory.jobs.models import Job
from framevory.media.models import DerivativeKind
from framevory.sources.models import Source, SourceKind
from framevory.storage.managed import ManagedStore
from framevory.uploads.models import Upload, UploadStatus

BATCH_SIZE = 200
_EXPIRED_UPLOADS = text("SELECT tenant_id, upload_id FROM expired_upload_refs(:max_rows)")
_PURGEABLE_ASSETS = text(
    "SELECT tenant_id, asset_id FROM purgeable_asset_refs(make_interval(days => :days), :max_rows)"
)


class UploadCleanup:
    """Abort uploads that expired before they were completed."""

    def __init__(
        self, session_factory: async_sessionmaker[AsyncSession], managed: ManagedStore
    ) -> None:
        self._session_factory = session_factory
        self._managed = managed

    async def __call__(self, job: Job) -> None:
        """Abort one batch of expired uploads."""
        async with self._session_factory() as db, db.begin():
            await set_worker_context(db)
            refs = (await db.execute(_EXPIRED_UPLOADS, {"max_rows": BATCH_SIZE})).all()
        for tenant_id, upload_id in refs:
            await self._abort(tenant_id, upload_id)

    async def _abort(self, tenant_id: UUID, upload_id: UUID) -> None:
        """Free the parts of one expired upload."""
        async with self._session_factory() as db, db.begin():
            await set_worker_context(db, tenant_id)
            upload = await db.get(Upload, upload_id, with_for_update=True)
            if upload is None or upload.status != UploadStatus.OPEN:
                return
            await self._managed.bucket.abort_multipart(
                self._managed.upload_key(tenant_id, upload_id), upload.multipart_id
            )
            upload.status = UploadStatus.ABORTED
            upload.error_code = "expired"


class AssetPurge:
    """Delete trashed uploads after the retention period, with their stored originals."""

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        managed: ManagedStore,
        retention: timedelta,
    ) -> None:
        self._session_factory = session_factory
        self._managed = managed
        self._retention_days = retention.days

    async def __call__(self, job: Job) -> None:
        """Purge one batch of trashed assets."""
        async with self._session_factory() as db, db.begin():
            await set_worker_context(db)
            refs = (
                await db.execute(
                    _PURGEABLE_ASSETS, {"days": self._retention_days, "max_rows": BATCH_SIZE}
                )
            ).all()
        for tenant_id, asset_id in refs:
            await self._purge(tenant_id, asset_id)

    async def _purge(self, tenant_id: UUID, asset_id: UUID) -> None:
        """Delete one trashed asset, its derivatives and, for uploads, its stored file."""
        async with self._session_factory() as db, db.begin():
            await set_worker_context(db, tenant_id)
            asset = await db.get(Asset, asset_id, with_for_update=True)
            if asset is None or asset.status != AssetStatus.DELETED:
                return
            kind = await db.scalar(select(Source.kind).where(Source.id == asset.source_id))
            if kind == SourceKind.MANAGED:
                await self._managed.bucket.delete(
                    self._managed.tenant_prefix(tenant_id) + asset.external_id
                )
            for derivative in DerivativeKind:
                await self._managed.bucket.delete(
                    self._managed.derivative_key(tenant_id, asset_id, derivative)
                )
            await db.delete(asset)
