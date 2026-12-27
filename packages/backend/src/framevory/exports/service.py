import asyncio
import json
from collections.abc import AsyncIterator, Sequence
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import ColumnElement, func, select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from framevory.assets.models import Asset
from framevory.audit.models import AuditResult
from framevory.audit.service import AuditEntry, AuditLog
from framevory.collections.models import Collection, CollectionAsset
from framevory.common.clock import utcnow
from framevory.common.errors import ConflictError, DomainError, NotFoundError
from framevory.db.context import set_worker_context
from framevory.events.models import Event, EventAsset
from framevory.exports.archive import ZipUpload, part_size, safe_name
from framevory.exports.models import ACTIVE_EXPORT_STATES, ExportStatus, OrganizationExport
from framevory.jobs.models import Job
from framevory.jobs.runner import PermanentJobError
from framevory.jobs.service import JobQueue, JobRequest
from framevory.media.models import Description
from framevory.orgs.models import Organization
from framevory.people.models import AssetPerson, Person
from framevory.sources.models import Source, SourceKind
from framevory.storage.managed import ManagedStore
from framevory.storage.ports import ObjectNotFoundError
from framevory.uploads.stores import UploadStores

EXPORT_KIND = "organization.export"
EXPIRE_KIND = "exports.expire"
EXPORT_QUEUE = "maintenance"
EXPORT_LOCK_KEY = 7_270_005
EXPORT_LIFETIME = timedelta(days=7)
DOCUMENT_NAME = "framevory-export.json"
FORMAT_VERSION = 1
BATCH_SIZE = 200
LIST_LIMIT = 10
_LOCK = text("SELECT pg_advisory_xact_lock(:key, hashtext(:tenant))")
_EXPIRED = text("SELECT tenant_id, export_id FROM expired_export_refs(:max_rows)")


def original_path(asset_id: UUID, name: str) -> str:
    """Return the path of an uploaded original inside the archive."""
    return f"originals/{asset_id}/{safe_name(name)}"


def exported(tenant_id: UUID) -> ColumnElement[bool]:
    """Match the assets that an export lists: not deleted and not behind upstream permissions."""
    return (
        (Asset.tenant_id == tenant_id)
        & Asset.deleted_at.is_(None)
        & Asset.source_id.in_(
            select(Source.id).where(Source.tenant_id == tenant_id, Source.upstream_acl.is_(False))
        )
    )


class ExportService:
    """Start organization exports, list them and hand out the finished archive."""

    def __init__(self, managed: ManagedStore, jobs: JobQueue, audit: AuditLog) -> None:
        self._managed = managed
        self._jobs = jobs
        self._audit = audit

    async def start(
        self,
        db: AsyncSession,
        tenant_id: UUID,
        *,
        user_id: UUID | None = None,
        token_name: str | None = None,
    ) -> OrganizationExport:
        """Queue an export, or return the one that is already waiting or running."""
        await db.execute(_LOCK, {"key": EXPORT_LOCK_KEY, "tenant": str(tenant_id)})
        active = await db.scalar(
            select(OrganizationExport).where(
                OrganizationExport.tenant_id == tenant_id,
                OrganizationExport.status.in_(ACTIVE_EXPORT_STATES),
            )
        )
        if active is not None:
            return active
        export = OrganizationExport(
            tenant_id=tenant_id, requested_by=user_id, requested_via=token_name
        )
        db.add(export)
        await db.flush()
        await self._jobs.enqueue(
            db,
            JobRequest(
                kind=EXPORT_KIND,
                queue=EXPORT_QUEUE,
                idempotency_key=f"export:{export.id}",
                tenant_id=tenant_id,
                payload={"export_id": str(export.id)},
                max_attempts=3,
            ),
        )
        details = {"token": token_name} if token_name else {}
        await self._record(db, "organization.export.start", export, user_id, details)
        await db.refresh(export)
        return export

    async def list_exports(self, db: AsyncSession, tenant_id: UUID) -> Sequence[OrganizationExport]:
        """Return the latest exports of an organization, newest first."""
        return (
            await db.scalars(
                select(OrganizationExport)
                .where(OrganizationExport.tenant_id == tenant_id)
                .order_by(OrganizationExport.created_at.desc())
                .limit(LIST_LIMIT)
            )
        ).all()

    async def get(self, db: AsyncSession, tenant_id: UUID, export_id: UUID) -> OrganizationExport:
        """Return one export of the organization."""
        export = await db.get(OrganizationExport, export_id)
        if export is None or export.tenant_id != tenant_id:
            raise NotFoundError("Export not found")
        return export

    async def download(
        self, db: AsyncSession, tenant_id: UUID, export_id: UUID, user_id: UUID
    ) -> tuple[OrganizationExport, str]:
        """Return a finished export and its archive key, and audit the download."""
        export = await self.get(db, tenant_id, export_id)
        if export.status != ExportStatus.READY or export.key is None:
            raise ConflictError("The export is not ready", code="export_not_ready")
        await self._record(db, "organization.export.download", export, user_id, {})
        return export, export.key

    async def _record(
        self,
        db: AsyncSession,
        action: str,
        export: OrganizationExport,
        user_id: UUID | None,
        details: dict[str, str],
    ) -> None:
        """Audit an export action in the organization's log."""
        await self._audit.record(
            db,
            AuditEntry(
                action,
                AuditResult.SUCCESS,
                tenant_id=export.tenant_id,
                actor_user_id=user_id,
                target_type="export",
                target_id=str(export.id),
                details=details,
            ),
        )


class OrganizationExporter:
    """Write the ZIP archive of an organization to the managed bucket."""

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        managed: ManagedStore,
        stores: UploadStores,
    ) -> None:
        self._session_factory = session_factory
        self._managed = managed
        self._stores = stores

    async def __call__(self, job: Job) -> None:
        """Build one export; the last failed attempt marks it failed."""
        if job.tenant_id is None:
            raise PermanentJobError("invalid_payload")
        tenant_id, export_id = job.tenant_id, UUID(str(job.payload["export_id"]))
        estimate = await self._begin(tenant_id, export_id)
        if estimate is None:
            return
        key = self._managed.export_key(tenant_id, export_id)
        try:
            size, files, assets = await self._write(tenant_id, key, part_size(estimate))
        except asyncio.CancelledError:
            await self._finish(tenant_id, export_id, error_code="cancelled")
            raise
        except PermanentJobError as exc:
            await self._finish(tenant_id, export_id, error_code=exc.code)
            raise
        except Exception as exc:
            if job.attempt >= job.max_attempts:
                code = exc.code if isinstance(exc, DomainError) else "export_failed"
                await self._finish(tenant_id, export_id, error_code=code)
            raise
        await self._finish(tenant_id, export_id, key=key, size=size, files=files, assets=assets)

    async def _begin(self, tenant_id: UUID, export_id: UUID) -> int | None:
        """Mark the export running and return the bytes of uploads it copies, or None to skip."""
        async with self._session_factory() as db, db.begin():
            await set_worker_context(db, tenant_id)
            export = await db.get(OrganizationExport, export_id, with_for_update=True)
            if export is None or export.status not in ACTIVE_EXPORT_STATES:
                return None
            export.status = ExportStatus.RUNNING
            total = await db.scalar(
                select(func.coalesce(func.sum(Asset.size), 0))
                .join(
                    Source, (Source.tenant_id == Asset.tenant_id) & (Source.id == Asset.source_id)
                )
                .where(exported(tenant_id), Source.kind == SourceKind.MANAGED)
            )
            return int(total or 0)

    async def _finish(
        self,
        tenant_id: UUID,
        export_id: UUID,
        *,
        key: str | None = None,
        size: int | None = None,
        files: int | None = None,
        assets: int | None = None,
        error_code: str | None = None,
    ) -> None:
        """Record the result of the export."""
        async with self._session_factory() as db, db.begin():
            await set_worker_context(db, tenant_id)
            export = await db.get(OrganizationExport, export_id, with_for_update=True)
            if export is None:
                return
            now = utcnow()
            export.finished_at = now
            if error_code is not None:
                export.status, export.error_code = ExportStatus.FAILED, error_code
                return
            export.status = ExportStatus.READY
            export.key, export.size = key, size
            export.file_count, export.asset_count = files, assets
            export.expires_at = now + EXPORT_LIFETIME

    async def _write(self, tenant_id: UUID, key: str, part_bytes: int) -> tuple[int, int, int]:
        """Copy the uploads, then the metadata document; return size, files and assets."""
        copied: set[UUID] = set()
        async with (
            self._stores.reader(tenant_id) as reader,
            ZipUpload(self._managed.bucket, key, part_bytes) as archive,
        ):
            async for asset_id, name, external_id, modified in self._uploads(tenant_id):
                stream = reader.open_stream(external_id)
                try:
                    first = await anext(stream, b"")
                except ObjectNotFoundError:
                    continue
                await archive.add(original_path(asset_id, name), _chain(first, stream), modified)
                copied.add(asset_id)
            document = ExportDocument(self._session_factory, tenant_id, copied)
            await archive.add(DOCUMENT_NAME, document.chunks(), utcnow(), compress=True)
        return archive.size, len(copied), document.asset_count

    async def _uploads(
        self, tenant_id: UUID
    ) -> AsyncIterator[tuple[UUID, str, str, datetime | None]]:
        """Yield the uploaded assets of the organization in id order, one batch at a time."""
        after: UUID | None = None
        while True:
            async with self._session_factory() as db, db.begin():
                await set_worker_context(db, tenant_id)
                statement = (
                    select(
                        Asset.id,
                        Asset.name,
                        Asset.external_id,
                        func.coalesce(Asset.modified_at, Asset.created_at),
                    )
                    .join(
                        Source,
                        (Source.tenant_id == Asset.tenant_id) & (Source.id == Asset.source_id),
                    )
                    .where(exported(tenant_id), Source.kind == SourceKind.MANAGED)
                    .order_by(Asset.id)
                    .limit(BATCH_SIZE)
                )
                if after is not None:
                    statement = statement.where(Asset.id > after)
                rows = (await db.execute(statement)).all()
            for row in rows:
                yield row[0], row[1], row[2], row[3]
            if len(rows) < BATCH_SIZE:
                return
            after = rows[-1][0]


class ExportDocument:
    """The JSON document of an export, written in pieces so that memory stays small."""

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        tenant_id: UUID,
        copied: set[UUID],
    ) -> None:
        self._session_factory = session_factory
        self._tenant_id = tenant_id
        self._copied = copied
        self.asset_count = 0

    async def chunks(self) -> AsyncIterator[bytes]:
        """Yield the document as UTF-8 JSON."""
        header = await self._header()
        yield _dump(header)[:-1].encode() + b',"assets":['
        async for index, item in _enumerate(self._assets()):
            self.asset_count += 1
            yield (b"," if index else b"") + _dump(item).encode()
        for name, items in (
            ("collections", self._collections()),
            ("events", self._events()),
            ("people", self._people()),
        ):
            yield f'],"{name}":['.encode()
            async for index, item in _enumerate(items):
                yield (b"," if index else b"") + _dump(item).encode()
        yield b"]}"

    async def _header(self) -> dict[str, Any]:
        """Return the format, the organization and its sources."""
        async with self._session_factory() as db, db.begin():
            await set_worker_context(db, self._tenant_id)
            organization = await db.get(Organization, self._tenant_id)
            if organization is None:
                raise PermanentJobError("not_found")
            sources = (
                await db.scalars(
                    select(Source)
                    .where(Source.tenant_id == self._tenant_id, Source.upstream_acl.is_(False))
                    .order_by(Source.created_at)
                )
            ).all()
            return {
                "format": "framevory-export",
                "version": FORMAT_VERSION,
                "exported_at": utcnow(),
                "organization": {
                    "id": organization.id,
                    "name": organization.name,
                    "slug": organization.slug,
                    "created_at": organization.created_at,
                },
                "sources": [
                    {"id": source.id, "name": source.name, "kind": source.kind}
                    for source in sources
                ],
            }

    async def _assets(self) -> AsyncIterator[dict[str, Any]]:
        """Yield every listed asset with its caption and its AI description."""
        after: UUID | None = None
        while True:
            async with self._session_factory() as db, db.begin():
                await set_worker_context(db, self._tenant_id)
                statement = (
                    select(Asset, Description)
                    .outerjoin(
                        Description,
                        (Description.tenant_id == Asset.tenant_id)
                        & (Description.asset_id == Asset.id),
                    )
                    .where(exported(self._tenant_id))
                    .order_by(Asset.id)
                    .limit(BATCH_SIZE)
                )
                if after is not None:
                    statement = statement.where(Asset.id > after)
                rows = (await db.execute(statement)).all()
            for asset, description in rows:
                yield self._asset(asset, description)
            if len(rows) < BATCH_SIZE:
                return
            after = rows[-1][0].id

    def _asset(self, asset: Asset, description: Description | None) -> dict[str, Any]:
        """Describe one asset; only uploads have a file in the archive."""
        copied = asset.id in self._copied
        return {
            "id": asset.id,
            "source_id": asset.source_id,
            "name": asset.name,
            "path": None if copied else asset.external_id,
            "file": original_path(asset.id, asset.name) if copied else None,
            "media_type": asset.media_type,
            "size": asset.size,
            "status": asset.status,
            "width": asset.width,
            "height": asset.height,
            "duration_ms": asset.duration_ms,
            "captured_at": asset.captured_at,
            "latitude": asset.latitude,
            "longitude": asset.longitude,
            "caption": asset.caption,
            "description": None
            if description is None
            else {
                "text": description.text,
                "language": description.language,
                "data": description.data,
                "provider": description.provider,
                "model": description.model,
            },
            "created_at": asset.created_at,
            "modified_at": asset.modified_at,
        }

    async def _collections(self) -> AsyncIterator[dict[str, Any]]:
        """Yield each collection with its listed assets."""
        for collection in await self._all(Collection):
            yield {
                "id": collection.id,
                "name": collection.name,
                "description": collection.description,
                "color": collection.color,
                "restricted": collection.restricted,
                "asset_ids": await self._members(
                    CollectionAsset.asset_id, CollectionAsset.collection_id == collection.id
                ),
            }

    async def _events(self) -> AsyncIterator[dict[str, Any]]:
        """Yield each event with its listed assets."""
        for event in await self._all(Event):
            yield {
                "id": event.id,
                "name": event.name,
                "description": event.description,
                "status": event.status,
                "starts_at": event.starts_at,
                "ends_at": event.ends_at,
                "asset_ids": await self._members(
                    EventAsset.asset_id, EventAsset.event_id == event.id
                ),
            }

    async def _people(self) -> AsyncIterator[dict[str, Any]]:
        """Yield each person tag with its listed assets."""
        for person in await self._all(Person):
            yield {
                "id": person.id,
                "name": person.name,
                "directory_ref": person.directory_ref,
                "asset_ids": await self._members(
                    AssetPerson.asset_id, AssetPerson.person_id == person.id
                ),
            }

    async def _all[T: (Collection, Event, Person)](self, model: type[T]) -> Sequence[T]:
        """Return every row of a tenant table in creation order."""
        async with self._session_factory() as db, db.begin():
            await set_worker_context(db, self._tenant_id)
            return (
                await db.scalars(
                    select(model)
                    .where(model.tenant_id == self._tenant_id)
                    .order_by(model.created_at, model.id)
                )
            ).all()

    async def _members(self, column: Any, condition: ColumnElement[bool]) -> list[UUID]:
        """Return the listed assets that a link table connects to one row."""
        async with self._session_factory() as db, db.begin():
            await set_worker_context(db, self._tenant_id)
            return list(
                await db.scalars(
                    select(column)
                    .join(Asset, (Asset.tenant_id == self._tenant_id) & (Asset.id == column))
                    .where(condition, exported(self._tenant_id))
                    .order_by(column)
                )
            )


class ExportExpiry:
    """Delete export archives after their lifetime."""

    def __init__(
        self, session_factory: async_sessionmaker[AsyncSession], managed: ManagedStore
    ) -> None:
        self._session_factory = session_factory
        self._managed = managed

    async def __call__(self, job: Job) -> None:
        """Expire one batch of exports."""
        async with self._session_factory() as db, db.begin():
            await set_worker_context(db)
            refs = (await db.execute(_EXPIRED, {"max_rows": BATCH_SIZE})).all()
        for tenant_id, export_id in refs:
            async with self._session_factory() as db, db.begin():
                await set_worker_context(db, tenant_id)
                export = await db.get(OrganizationExport, export_id, with_for_update=True)
                if export is None or export.status != ExportStatus.READY:
                    continue
                if export.key is not None:
                    await self._managed.bucket.delete(export.key)
                export.status, export.key = ExportStatus.EXPIRED, None


async def _chain(first: bytes, rest: AsyncIterator[bytes]) -> AsyncIterator[bytes]:
    """Yield a chunk that was read ahead, then the rest of the stream."""
    if first:
        yield first
    async for chunk in rest:
        yield chunk


async def _enumerate[T](items: AsyncIterator[T]) -> AsyncIterator[tuple[int, T]]:
    """Yield the items of an async stream with their index, from zero."""
    index = 0
    async for item in items:
        yield index, item
        index += 1


def _dump(value: dict[str, Any]) -> str:
    """Encode a value as compact JSON with ISO times, string ids and decimal numbers."""
    return json.dumps(value, default=_json_value, ensure_ascii=False, separators=(",", ":"))


def _json_value(value: object) -> object:
    """Convert the values that JSON does not know."""
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, UUID):
        return str(value)
    if isinstance(value, Decimal):
        return float(value)
    raise TypeError(type(value).__name__)
