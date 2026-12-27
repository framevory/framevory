from collections.abc import Sequence
from contextlib import suppress
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import exists, func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from framevory.assets.models import Asset
from framevory.audit.models import AuditResult
from framevory.audit.service import AuditEntry, AuditLog
from framevory.common.errors import InvalidInputError, NotFoundError
from framevory.common.ids import uuid7
from framevory.jobs.models import ACTIVE_STATES, Job
from framevory.jobs.service import JobQueue
from framevory.orgs.access import OrgAccess
from framevory.orgs.models import Role
from framevory.sources.models import SourceAccess
from framevory.sources.service import SourceService
from framevory.storage.external import S3Credentials, S3Settings
from framevory.storage.media_types import media_type_for
from framevory.storage.ports import StorageUnavailableError
from framevory.storage.s3 import UPLOAD_PREFIX
from framevory.uploads.models import UploadStore
from framevory.uploads.move import move_job, move_key
from framevory.uploads.stores import UploadArea, UploadStores, stored_elsewhere

STORE_LOCK_KEY = 7_270_006  # arbitrary advisory lock id reserved for upload storage changes
MAX_LISTED_KEYS = 10_000
PROBE = b"Framevory storage check"
_LOCK = text("SELECT pg_advisory_xact_lock(:key, hashtext(:tenant))")


class UploadStorageRefusedError(InvalidInputError):
    """The bucket cannot be reached, or its keys cannot list, write, read and delete."""

    code = "upload_storage_refused"


@dataclass(frozen=True)
class UploadStorageView:
    """The storage of new uploads and the files that are in another storage."""

    settings: S3Settings | None
    files_elsewhere: int
    external_files: int
    moving: bool


@dataclass(frozen=True)
class BucketTarget:
    """An external bucket for uploads; without keys, the stored keys of the bucket apply."""

    settings: S3Settings
    credentials: S3Credentials | None


@dataclass(frozen=True)
class ExistingFiles:
    """Who sees the photos that the bucket already holds."""

    access: SourceAccess
    group_ids: Sequence[UUID]


@dataclass(frozen=True)
class BucketReport:
    """What a change to a bucket can move and what the bucket already holds."""

    movable_files: int
    existing_files: int
    existing_more: bool
    already_source: bool


class UploadStorageService:
    """Let organization admins select where uploads go: the managed bucket or their own bucket."""

    def __init__(
        self, stores: UploadStores, sources: SourceService, jobs: JobQueue, audit: AuditLog
    ) -> None:
        self._stores = stores
        self._sources = sources
        self._jobs = jobs
        self._audit = audit

    async def view(self, db: AsyncSession, access: OrgAccess) -> UploadStorageView:
        """Describe the storage of new uploads without its keys; admins only."""
        access.require(Role.ADMIN)
        store = await self._stores.active(db, access.tenant_id)
        store_id = store.id if store else None
        return UploadStorageView(
            settings=S3Settings.model_validate(store.settings) if store else None,
            files_elsewhere=await self._count_elsewhere(db, access.tenant_id, store_id),
            external_files=await self._count_elsewhere(db, access.tenant_id, None),
            moving=await self._moving(db, access.tenant_id, store_id),
        )

    async def check(
        self, db: AsyncSession, access: OrgAccess, target: BucketTarget
    ) -> BucketReport:
        """Test a bucket and count the files that a change to it can move or add."""
        access.require(Role.ADMIN)
        store = await self._known(db, access.tenant_id, target.settings)
        async with self._stores.connect(
            access.tenant_id, target.settings, self._keys(store, target)
        ) as area:
            await self._probe(area)
            existing, more = await self._existing(area)
        source = await self._sources.whole_bucket(db, access.tenant_id, target.settings)
        return BucketReport(
            movable_files=await self._count_elsewhere(
                db, access.tenant_id, store.id if store else uuid7()
            ),
            existing_files=existing,
            existing_more=more,
            already_source=source is not None,
        )

    async def use_internal(
        self, db: AsyncSession, access: OrgAccess, *, move_uploads: bool
    ) -> UploadStorageView:
        """Send new uploads to the managed bucket."""
        await self._begin(db, access)
        await self._activate(db, access, None, move_uploads=move_uploads)
        return await self.view(db, access)

    async def use_bucket(
        self,
        db: AsyncSession,
        access: OrgAccess,
        target: BucketTarget,
        *,
        move_uploads: bool,
        existing: ExistingFiles | None,
    ) -> UploadStorageView:
        """Send new uploads to an external bucket and, on request, add its photos as a source."""
        await self._begin(db, access)
        store = await self._known(db, access.tenant_id, target.settings)
        keys = self._keys(store, target)
        async with self._stores.connect(access.tenant_id, target.settings, keys) as area:
            await self._probe(area)
        source = await self._sources.whole_bucket(db, access.tenant_id, target.settings)
        if store is None:
            store = UploadStore(
                id=uuid7(), tenant_id=access.tenant_id, active=False, created_by=access.user_id
            )
        elif source is not None and target.credentials is not None:
            with suppress(InvalidInputError):
                self._sources.replace_keys(source, self._stores.credentials(store), keys)
        store.settings = target.settings.model_dump(mode="json")
        self._stores.seal(store, keys)
        db.add(store)
        await self._activate(db, access, store, move_uploads=move_uploads)
        if existing is not None and source is None:
            await self._sources.create_s3(
                db,
                access,
                await self._sources.free_name(db, access.tenant_id, target.settings.bucket),
                target.settings,
                keys,
                existing.access,
                existing.group_ids,
            )
        return await self.view(db, access)

    async def _begin(self, db: AsyncSession, access: OrgAccess) -> None:
        """Allow the change to admins and let only one change run at a time."""
        access.require(Role.ADMIN)
        access.require_active()
        await db.execute(_LOCK, {"key": STORE_LOCK_KEY, "tenant": str(access.tenant_id)})

    async def _activate(
        self, db: AsyncSession, access: OrgAccess, store: UploadStore | None, *, move_uploads: bool
    ) -> None:
        """Make one storage the target of new uploads and queue the move of older ones."""
        current = await self._stores.active(db, access.tenant_id)
        if current is not None and current is not store:
            current.active = False
            await db.flush()
        if store is not None:
            store.active = True
            await db.flush()
        if move_uploads:
            await self._jobs.enqueue(db, move_job(access.tenant_id, store.id if store else None))
        await self._audit.record(
            db,
            AuditEntry(
                "storage.uploads.set",
                AuditResult.SUCCESS,
                tenant_id=access.tenant_id,
                actor_user_id=access.user_id,
                target_type="upload_storage",
                target_id=str(store.id) if store else "internal",
                details={"move": "yes" if move_uploads else "no"},
            ),
        )

    async def _known(
        self, db: AsyncSession, tenant_id: UUID, settings: S3Settings
    ) -> UploadStore | None:
        """Return the storage that the organization already has for a bucket."""
        stores = await db.scalars(select(UploadStore).where(UploadStore.tenant_id == tenant_id))
        for store in stores:
            if S3Settings.model_validate(store.settings).same_bucket(settings):
                return store
        return None

    def _keys(self, store: UploadStore | None, target: BucketTarget) -> S3Credentials:
        """Return the given keys; stored keys apply only to the bucket they belong to."""
        if target.credentials is not None:
            return target.credentials
        if store is None:
            raise InvalidInputError("Enter the keys of this bucket", code="bucket_keys_required")
        return self._stores.credentials(store)

    @staticmethod
    async def _probe(area: UploadArea) -> None:
        """Write, read and delete a small object below the upload prefix."""
        key = area.key(f"check-{uuid7()}")
        try:
            await area.bucket.put(key, PROBE, "text/plain")
            stored = b"".join([chunk async for chunk in area.bucket.stream(key)])
            await area.bucket.delete(key)
        except (StorageUnavailableError, NotFoundError) as exc:
            raise UploadStorageRefusedError("The bucket refused the test") from exc
        if stored != PROBE:
            raise UploadStorageRefusedError("The bucket returned other data")

    @staticmethod
    async def _existing(area: UploadArea) -> tuple[int, bool]:
        """Count the photos and videos of the bucket; tell whether the count stopped early."""
        files = listed = 0
        try:
            async for key, _, _, _ in area.bucket.iter_keys():
                if listed == MAX_LISTED_KEYS:
                    return files, True
                listed += 1
                if not key.startswith(UPLOAD_PREFIX) and media_type_for(key) is not None:
                    files += 1
        except StorageUnavailableError as exc:
            raise UploadStorageRefusedError("The bucket cannot be listed") from exc
        return files, False

    @staticmethod
    async def _count_elsewhere(db: AsyncSession, tenant_id: UUID, store_id: UUID | None) -> int:
        """Count the uploads that are not in one storage."""
        statement = stored_elsewhere(tenant_id, store_id).with_only_columns(func.count(Asset.id))
        return await db.scalar(statement) or 0

    @staticmethod
    async def _moving(db: AsyncSession, tenant_id: UUID, store_id: UUID | None) -> bool:
        """Tell whether a move to the storage waits or runs."""
        return bool(
            await db.scalar(
                select(
                    exists().where(
                        Job.tenant_id == tenant_id,
                        Job.idempotency_key == move_key(tenant_id, store_id),
                        Job.state.in_(ACTIVE_STATES),
                    )
                )
            )
        )
