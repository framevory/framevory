from collections.abc import AsyncGenerator, AsyncIterator
from contextlib import AsyncExitStack, aclosing, asynccontextmanager
from dataclasses import dataclass
from datetime import timedelta
from typing import Self
from uuid import UUID

from sqlalchemy import Select, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from framevory.assets.models import Asset, AssetStatus
from framevory.common.crypto import SecretBox, SecretBoxError
from framevory.common.errors import InvalidInputError, NotFoundError
from framevory.config.schema import StorageConfig
from framevory.db.context import set_worker_context
from framevory.jobs.service import JobRequest
from framevory.sources.models import Source, SourceKind
from framevory.storage.external import S3Credentials, S3Settings, open_external
from framevory.storage.managed import ManagedStore
from framevory.storage.ports import ByteRange, Capabilities, ObjectInfo, ObjectNotFoundError
from framevory.storage.s3 import UPLOAD_PREFIX, S3Bucket
from framevory.uploads.models import UploadStore

DELETE_KIND = "upload.delete"
DELETE_ATTEMPTS = 10


def location_prefix(store_id: UUID | None) -> str:
    """Return the start of the external ids of the files in one storage."""
    return "uploads/" if store_id is None else f"stores/{store_id}/uploads/"


@dataclass(frozen=True)
class UploadLocation:
    """The storage of an uploaded file, None for the managed bucket, and its object name."""

    store_id: UUID | None
    name: str

    @classmethod
    def parse(cls, external_id: str) -> Self:
        """Read the location from the external id of an uploaded asset."""
        start, separator, name = external_id.rpartition("uploads/")
        if not separator or not name:
            raise ObjectNotFoundError("The upload has no valid location")
        store_id = start.removeprefix("stores/").removesuffix("/")
        return cls(UUID(store_id) if store_id else None, name)

    @property
    def external_id(self) -> str:
        """Return the external id of the asset at this location."""
        return location_prefix(self.store_id) + self.name


@dataclass(frozen=True)
class UploadArea:
    """An open bucket and the key prefix that holds the uploads of one organization."""

    bucket: S3Bucket
    prefix: str

    def key(self, name: str | UUID) -> str:
        """Return the full key of an uploaded object."""
        return f"{self.prefix}{name}"


def delete_job(tenant_id: UUID, external_id: str, delay: timedelta = timedelta(0)) -> JobRequest:
    """Describe the deletion of a stored upload that no asset uses."""
    return JobRequest(
        kind=DELETE_KIND,
        queue="maintenance",
        idempotency_key=f"{DELETE_KIND}:{external_id}",
        tenant_id=tenant_id,
        payload={"external_id": external_id},
        max_attempts=DELETE_ATTEMPTS,
        delay=delay,
    )


def stored_elsewhere(tenant_id: UUID, store_id: UUID | None) -> Select[tuple[Asset]]:
    """Select the uploaded files that are not in one storage; lost files do not count."""
    return (
        select(Asset)
        .join(Source, (Source.tenant_id == Asset.tenant_id) & (Source.id == Asset.source_id))
        .where(
            Asset.tenant_id == tenant_id,
            Source.kind == SourceKind.MANAGED,
            Asset.status != AssetStatus.MISSING,
            ~Asset.external_id.startswith(location_prefix(store_id)),
        )
    )


def _context(store: UploadStore) -> bytes:
    """Bind sealed credentials to their storage."""
    return f"upload-store:{store.tenant_id}:{store.id}".encode()


class UploadStores:
    """Open the storage of uploads: the managed bucket or an external one of the organization."""

    def __init__(
        self,
        config: StorageConfig,
        managed: ManagedStore,
        box: SecretBox,
        session_factory: async_sessionmaker[AsyncSession],
    ) -> None:
        self._allow_private = config.allow_private_endpoints
        self._managed = managed
        self._box = box
        self._session_factory = session_factory

    @staticmethod
    async def active(db: AsyncSession, tenant_id: UUID) -> UploadStore | None:
        """Return the external storage of new uploads, or None for the managed bucket."""
        return await db.scalar(
            select(UploadStore).where(
                UploadStore.tenant_id == tenant_id, UploadStore.active.is_(True)
            )
        )

    @staticmethod
    async def find(db: AsyncSession, tenant_id: UUID, store_id: UUID | None) -> UploadStore | None:
        """Return an external storage by its id; no id means the managed bucket."""
        if store_id is None:
            return None
        store = await db.scalar(
            select(UploadStore).where(
                UploadStore.tenant_id == tenant_id, UploadStore.id == store_id
            )
        )
        if store is None:
            raise NotFoundError("Upload storage not found")
        return store

    def seal(self, store: UploadStore, credentials: S3Credentials) -> None:
        """Store the keys of an external storage encrypted."""
        store.credentials = self._box.seal(
            credentials.model_dump_json().encode(), context=_context(store)
        )

    def credentials(self, store: UploadStore) -> S3Credentials:
        """Return the keys of an external storage."""
        try:
            opened = self._box.open(store.credentials, context=_context(store))
        except SecretBoxError as exc:
            raise InvalidInputError(
                "The stored credentials cannot be read; enter them again",
                code="credentials_unreadable",
            ) from exc
        return S3Credentials.model_validate_json(opened)

    @asynccontextmanager
    async def connect(
        self, tenant_id: UUID, settings: S3Settings, credentials: S3Credentials
    ) -> AsyncIterator[UploadArea]:
        """Open the upload area of an organization in an external bucket."""
        async with open_external(settings, credentials, allow_private=self._allow_private) as s3:
            yield UploadArea(s3, f"{UPLOAD_PREFIX}{tenant_id}/")

    @asynccontextmanager
    async def open(self, tenant_id: UUID, store: UploadStore | None) -> AsyncIterator[UploadArea]:
        """Open the upload area of an organization in one storage."""
        if store is None:
            prefix = self._managed.tenant_prefix(tenant_id) + location_prefix(None)
            yield UploadArea(self._managed.bucket, prefix)
            return
        settings = S3Settings.model_validate(store.settings)
        async with self.connect(tenant_id, settings, self.credentials(store)) as area:
            yield area

    @asynccontextmanager
    async def open_stored(
        self, tenant_id: UUID, store_id: UUID | None
    ) -> AsyncIterator[UploadArea]:
        """Open a storage by its id, which a separate transaction reads."""
        store = None
        if store_id is not None:
            async with self._session_factory() as db, db.begin():
                await set_worker_context(db, tenant_id)
                store = await self.find(db, tenant_id, store_id)
        async with self.open(tenant_id, store) as area:
            yield area

    @asynccontextmanager
    async def reader(self, tenant_id: UUID) -> AsyncIterator["UploadReader"]:
        """Open read access to the uploads of an organization in every storage."""
        async with AsyncExitStack() as stack:
            yield UploadReader(self, tenant_id, stack)

    async def check(self, tenant_id: UUID) -> None:
        """Verify that the storage of new uploads is reachable."""
        async with self._session_factory() as db, db.begin():
            await set_worker_context(db, tenant_id)
            store = await self.active(db, tenant_id)
        async with self.open(tenant_id, store) as area:
            await area.bucket.check()


class UploadReader:
    """Read-only access to the uploads of one organization, wherever each file is."""

    capabilities = Capabilities(list=False, read=True, write=False)

    def __init__(
        self, stores: UploadStores, tenant_id: UUID, stack: AsyncExitStack[bool | None]
    ) -> None:
        self._stores = stores
        self._tenant_id = tenant_id
        self._stack = stack
        self._areas: dict[UUID | None, UploadArea] = {}

    async def check(self) -> None:
        """Verify that the storage of new uploads is reachable."""
        await self._stores.check(self._tenant_id)

    def iter_objects(self, start_after: str | None = None) -> AsyncIterator[ObjectInfo]:
        """Refuse a listing; assets of uploads come only from verified uploads."""
        raise InvalidInputError("The upload source does not need a scan", code="not_syncable")

    async def stat(self, external_id: str) -> ObjectInfo:
        """Return the current size and version of one file."""
        bucket, key = await self._locate(external_id)
        size, etag, modified = await bucket.head(key)
        name = external_id.rsplit("/", 1)[-1]
        return ObjectInfo(external_id, name, size, etag, modified)

    async def open_stream(
        self, external_id: str, byte_range: ByteRange | None = None
    ) -> AsyncGenerator[bytes]:
        """Stream one file or a range of it."""
        bucket, key = await self._locate(external_id)
        async with aclosing(bucket.stream(key, byte_range)) as chunks:
            async for chunk in chunks:
                yield chunk

    async def _locate(self, external_id: str) -> tuple[S3Bucket, str]:
        """Return the bucket and key of a file; a storage opens on first use."""
        location = UploadLocation.parse(external_id)
        area = self._areas.get(location.store_id)
        if area is None:
            area = await self._stack.enter_async_context(
                self._stores.open_stored(self._tenant_id, location.store_id)
            )
            self._areas[location.store_id] = area
        return area.bucket, area.key(location.name)
