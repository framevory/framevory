import hashlib
import logging
from collections.abc import AsyncGenerator, Sequence
from contextlib import aclosing
from dataclasses import dataclass
from datetime import timedelta
from uuid import UUID

from sqlalchemy import exists, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from framevory.assets.models import Asset
from framevory.common.errors import InvalidInputError, NotFoundError, ServiceUnavailableError
from framevory.common.ids import uuid7
from framevory.db.context import set_worker_context
from framevory.jobs.models import Job
from framevory.jobs.runner import PermanentJobError
from framevory.jobs.service import JobQueue, JobRequest
from framevory.sources.models import Source, SourceKind
from framevory.storage.ports import StorageUnavailableError
from framevory.storage.s3 import UPLOAD_PART_BYTES
from framevory.uploads.service import plan_parts
from framevory.uploads.stores import (
    UploadArea,
    UploadLocation,
    UploadReader,
    UploadStores,
    delete_job,
    stored_elsewhere,
)

logger = logging.getLogger(__name__)

MOVE_KIND = "uploads.move"
BATCH_SIZE = 100
MAX_FAILURES_IN_A_ROW = 3
OLD_COPY_LIFETIME = timedelta(hours=1)  # a running download or index job can still read it
DEFAULT_TYPE = "application/octet-stream"


class MoveIncompleteError(ServiceUnavailableError):
    """Some uploads cannot be moved now; they stay where they are."""

    code = "uploads_not_moved"


class StorageChangedError(Exception):
    """The upload storage is not the target of the move any more."""


@dataclass(frozen=True)
class StoredFile:
    """An uploaded file that must move to another storage."""

    asset_id: UUID
    external_id: str
    media_type: str
    size: int
    sha256: bytes | None


def move_key(tenant_id: UUID, store_id: UUID | None) -> str:
    """Return the idempotency key of the move to one storage."""
    return f"{MOVE_KIND}:{tenant_id}:{store_id or 'internal'}"


def move_job(tenant_id: UUID, store_id: UUID | None) -> JobRequest:
    """Describe the move of every upload to one storage; None means the managed bucket."""
    return JobRequest(
        kind=MOVE_KIND,
        queue="maintenance",
        idempotency_key=move_key(tenant_id, store_id),
        tenant_id=tenant_id,
        payload={"store_id": str(store_id) if store_id else None},
    )


class UploadMover:
    """Copy uploads to the current storage, check each copy, then switch the asset to it."""

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        stores: UploadStores,
        jobs: JobQueue,
    ) -> None:
        self._session_factory = session_factory
        self._stores = stores
        self._jobs = jobs

    async def __call__(self, job: Job) -> None:
        """Move the files that are elsewhere; a retry continues with the ones that remain."""
        if job.tenant_id is None:
            raise PermanentJobError("invalid_payload")
        store_id = UUID(job.payload["store_id"]) if job.payload.get("store_id") else None
        failed = 0
        async with (
            self._stores.reader(job.tenant_id) as reader,
            self._stores.open_stored(job.tenant_id, store_id) as target,
        ):
            try:
                failed = await self._move_all(job.tenant_id, store_id, reader, target)
            except StorageChangedError:
                logger.info("Job %s stops: the upload storage changed", job.id)
        if failed:
            raise MoveIncompleteError("Some uploads cannot be moved")

    async def _move_all(
        self, tenant_id: UUID, store_id: UUID | None, reader: UploadReader, target: UploadArea
    ) -> int:
        """Move the files in id order and return how many failed; stop when nothing works."""
        failed = in_a_row = 0
        after: UUID | None = None
        while files := await self._batch(tenant_id, store_id, after):
            for file in files:
                try:
                    await self._move(tenant_id, store_id, file, reader, target)
                    in_a_row = 0
                except (StorageUnavailableError, NotFoundError, InvalidInputError) as exc:
                    logger.warning("Asset %s stays in its storage: %s", file.asset_id, exc.code)
                    failed += 1
                    in_a_row += 1
                    if in_a_row == MAX_FAILURES_IN_A_ROW:
                        return failed
            after = files[-1].asset_id
        return failed

    async def _batch(
        self, tenant_id: UUID, store_id: UUID | None, after: UUID | None
    ) -> Sequence[StoredFile]:
        """Return the next files that are not in the target storage."""
        statement = stored_elsewhere(tenant_id, store_id).order_by(Asset.id).limit(BATCH_SIZE)
        if after is not None:
            statement = statement.where(Asset.id > after)
        async with self._session_factory() as db, db.begin():
            await set_worker_context(db, tenant_id)
            await self._require_target(db, tenant_id, store_id)
            return [
                StoredFile(
                    asset.id,
                    asset.external_id,
                    asset.media_type or DEFAULT_TYPE,
                    asset.size,
                    asset.sha256,
                )
                for asset in await db.scalars(statement)
            ]

    async def _require_target(
        self, db: AsyncSession, tenant_id: UUID, store_id: UUID | None
    ) -> None:
        """Stop when an admin selected another storage after the job started."""
        active = await self._stores.active(db, tenant_id)
        if (active.id if active else None) != store_id:
            raise StorageChangedError

    async def _move(
        self,
        tenant_id: UUID,
        store_id: UUID | None,
        file: StoredFile,
        reader: UploadReader,
        target: UploadArea,
    ) -> None:
        """Move one file; its new name is never used again, so a late deletion cannot hit it."""
        location = UploadLocation(store_id, str(uuid7()))
        key = target.key(location.name)
        try:
            await self._copy(file, reader, target, key)
            async with self._session_factory() as db, db.begin():
                await set_worker_context(db, tenant_id)
                await self._require_target(db, tenant_id, store_id)
                await self._switch(db, tenant_id, file, location)
        except BaseException:
            await self._discard(tenant_id, location)
            raise

    @staticmethod
    async def _copy(file: StoredFile, reader: UploadReader, target: UploadArea, key: str) -> None:
        """Copy one file, then read the copy again and compare its checksum."""
        original, copy = hashlib.sha256(), hashlib.sha256()
        part_bytes = max(UPLOAD_PART_BYTES, plan_parts(file.size)[0])

        async def chunks() -> AsyncGenerator[bytes]:
            async with aclosing(reader.open_stream(file.external_id)) as stream:
                async for chunk in stream:
                    original.update(chunk)
                    yield chunk

        await target.bucket.put_stream(key, chunks(), file.media_type, part_bytes)
        async for chunk in target.bucket.stream(key):
            copy.update(chunk)
        expected = file.sha256 or original.digest()
        if not original.digest() == copy.digest() == expected:
            raise StorageUnavailableError("The copy is not equal to the file")

    async def _switch(
        self, db: AsyncSession, tenant_id: UUID, file: StoredFile, location: UploadLocation
    ) -> None:
        """Point the asset to its copy and delete the old file later."""
        asset = await db.get(Asset, file.asset_id, with_for_update=True)
        if asset is None or asset.external_id != file.external_id:
            await self._jobs.enqueue(db, delete_job(tenant_id, location.external_id))
            return
        asset.external_id = location.external_id
        await self._jobs.enqueue(db, delete_job(tenant_id, file.external_id, OLD_COPY_LIFETIME))

    async def _discard(self, tenant_id: UUID, location: UploadLocation) -> None:
        """Queue the deletion of a copy that no asset uses."""
        async with self._session_factory() as db, db.begin():
            await set_worker_context(db, tenant_id)
            await self._jobs.enqueue(
                db, delete_job(tenant_id, location.external_id, OLD_COPY_LIFETIME)
            )


class StoredUploadDelete:
    """Delete one stored upload after a check that no asset uses it."""

    def __init__(
        self, session_factory: async_sessionmaker[AsyncSession], stores: UploadStores
    ) -> None:
        self._session_factory = session_factory
        self._stores = stores

    async def __call__(self, job: Job) -> None:
        """Delete the object that the job names."""
        if job.tenant_id is None:
            raise PermanentJobError("invalid_payload")
        external_id = str(job.payload["external_id"])
        location = UploadLocation.parse(external_id)
        async with self._session_factory() as db, db.begin():
            await set_worker_context(db, job.tenant_id)
            used = await db.scalar(
                select(
                    exists().where(
                        Asset.tenant_id == job.tenant_id,
                        Asset.external_id == external_id,
                        Source.id == Asset.source_id,
                        Source.kind == SourceKind.MANAGED,
                    )
                )
            )
            store = await self._stores.find(db, job.tenant_id, location.store_id)
        if used:
            return
        async with self._stores.open(job.tenant_id, store) as area:
            await area.bucket.delete(area.key(location.name))
