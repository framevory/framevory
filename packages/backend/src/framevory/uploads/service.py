import hashlib
import math
from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import timedelta
from pathlib import PurePosixPath
from uuid import UUID

from sqlalchemy import and_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from framevory.assets.access import asset_visible
from framevory.assets.models import Asset, AssetStatus
from framevory.audit.models import AuditResult
from framevory.audit.service import AuditEntry, AuditLog
from framevory.common.clock import utcnow
from framevory.common.errors import (
    ConflictError,
    InvalidInputError,
    NotFoundError,
)
from framevory.common.ids import uuid7
from framevory.config.schema import StorageConfig
from framevory.jobs.service import JobQueue, JobRequest
from framevory.orgs.access import OrgAccess
from framevory.orgs.models import Role
from framevory.quotas.service import QuotaService
from framevory.sources.service import SourceService
from framevory.storage.media_types import MEDIA_TYPES, media_type_for
from framevory.storage.s3 import UploadedPart
from framevory.uploads.models import Upload, UploadPart, UploadStatus
from framevory.uploads.stores import UploadArea, UploadStores

MIN_PART_BYTES = 8 * 1024 * 1024
MAX_PARTS = 10_000
MAX_NAME_LENGTH = 255
MEDIA_CPU_QUEUE = "media_cpu"


@dataclass(frozen=True)
class UploadRequest:
    """What a client declares before it sends a file."""

    name: str
    size: int
    media_type: str
    sha256: bytes
    idempotency_key: str


def plan_parts(size: int) -> tuple[int, int]:
    """Return part size and part count; parts are whole MiB and at most 10 000."""
    mebibyte = 1024 * 1024
    part_size = max(MIN_PART_BYTES, math.ceil(size / MAX_PARTS / mebibyte) * mebibyte)
    return part_size, max(1, math.ceil(size / part_size))


def clean_name(name: str) -> str:
    """Keep only the final file name and refuse control characters."""
    base = PurePosixPath(name.replace("\\", "/")).name.strip()
    if base in {"", ".", ".."} or len(base) > MAX_NAME_LENGTH or any(ord(c) < 32 for c in base):
        raise InvalidInputError("The file name is not valid", code="invalid_file_name")
    return base


class UploadService:
    """Resumable uploads into the upload storage, verified before they become assets."""

    def __init__(
        self,
        config: StorageConfig,
        stores: UploadStores,
        sources: SourceService,
        jobs: JobQueue,
        quotas: QuotaService,
        audit: AuditLog,
    ) -> None:
        self._config = config
        self._stores = stores
        self._sources = sources
        self._jobs = jobs
        self._quotas = quotas
        self._audit = audit

    async def create(self, db: AsyncSession, access: OrgAccess, request: UploadRequest) -> Upload:
        """Start an upload, or return the one already started with the same key."""
        access.require(Role.EDITOR)
        access.require_active()
        name = clean_name(request.name)
        existing = await db.scalar(
            select(Upload).where(
                Upload.tenant_id == access.tenant_id,
                Upload.created_by == access.user_id,
                Upload.idempotency_key == request.idempotency_key,
            )
        )
        if existing is not None:
            if (existing.size, existing.sha256, existing.name) != (
                request.size,
                request.sha256,
                name,
            ):
                raise ConflictError(
                    "This idempotency key belongs to another file", code="idempotency_conflict"
                )
            return existing
        if request.size < 1:
            raise InvalidInputError("The file is empty", code="empty_file")
        if request.size > self._config.max_upload_bytes:
            raise InvalidInputError("The file is too large", code="file_too_large")
        if media_type_for(name) is None and request.media_type not in MEDIA_TYPES.values():
            raise InvalidInputError(
                "Only image and video files are accepted", code="unsupported_media_type"
            )
        await self._quotas.reserve_upload(db, access.tenant_id, request.size)
        source = await self._sources.ensure_managed(db, access)
        upload_id = uuid7()
        part_size, part_count = plan_parts(request.size)
        declared = media_type_for(name) or request.media_type
        store = await self._stores.active(db, access.tenant_id)
        async with self._stores.open(access.tenant_id, store) as area:
            multipart_id = await area.bucket.create_multipart(area.key(upload_id), declared)
        upload = Upload(
            id=upload_id,
            tenant_id=access.tenant_id,
            source_id=source.id,
            store_id=store.id if store else None,
            created_by=access.user_id,
            idempotency_key=request.idempotency_key,
            name=name,
            declared_type=declared,
            size=request.size,
            sha256=request.sha256,
            part_size=part_size,
            part_count=part_count,
            multipart_id=multipart_id,
            status=UploadStatus.OPEN,
            expires_at=utcnow() + timedelta(hours=self._config.upload_ttl_hours),
        )
        db.add(upload)
        await db.flush()
        await self._record(db, access, "upload.create", upload.id)
        return upload

    async def get(self, db: AsyncSession, access: OrgAccess, upload_id: UUID) -> Upload:
        """Return an upload of the member, or any upload for an admin."""
        statement = select(Upload).where(
            Upload.id == upload_id, Upload.tenant_id == access.tenant_id
        )
        if access.role != Role.ADMIN:
            statement = statement.where(Upload.created_by == access.user_id)
        upload = await db.scalar(statement)
        if upload is None:
            raise NotFoundError("Upload not found")
        return upload

    async def history(
        self, db: AsyncSession, access: OrgAccess, *, limit: int, before: UUID | None = None
    ) -> Sequence[tuple[Upload, UUID | None]]:
        """Return the member's own uploads, newest first before a cursor.

        The second value is the asset of the upload while the member can open it.
        """
        statement = (
            select(Upload, Asset.id)
            .outerjoin(
                Asset,
                and_(
                    Asset.tenant_id == Upload.tenant_id,
                    Asset.id == Upload.asset_id,
                    Asset.status != AssetStatus.DELETED,
                    asset_visible(access),
                ),
            )
            .where(Upload.tenant_id == access.tenant_id, Upload.created_by == access.user_id)
            .order_by(Upload.id.desc())
            .limit(limit)
        )
        if before is not None:
            statement = statement.where(Upload.id < before)
        rows = await db.execute(statement)
        return [(upload, asset_id) for upload, asset_id in rows]

    async def parts(self, db: AsyncSession, upload: Upload) -> Sequence[UploadPart]:
        """Return the parts stored so far, in order."""
        return (
            await db.scalars(
                select(UploadPart)
                .where(UploadPart.upload_id == upload.id)
                .order_by(UploadPart.number)
            )
        ).all()

    def expected_part_size(self, upload: Upload, number: int) -> int:
        """Return the exact size of a part; only the last part may be shorter."""
        if not 1 <= number <= upload.part_count:
            raise InvalidInputError("The part number is out of range", code="invalid_part")
        if number < upload.part_count:
            return upload.part_size
        return upload.size - upload.part_size * (upload.part_count - 1)

    async def open_for_parts(self, db: AsyncSession, access: OrgAccess, upload_id: UUID) -> Upload:
        """Return an upload that still accepts parts."""
        access.require(Role.EDITOR)
        upload = await self.get(db, access, upload_id)
        if upload.status != UploadStatus.OPEN:
            raise ConflictError("The upload no longer accepts parts", code="upload_closed")
        if upload.expires_at <= utcnow():
            raise ConflictError("The upload has expired", code="upload_expired")
        return upload

    async def put_part(
        self,
        db: AsyncSession,
        access: OrgAccess,
        upload_id: UUID,
        number: int,
        data: bytes,
        digest: bytes,
    ) -> UploadPart:
        """Store one part after checking its size and SHA-256; sending it again replaces it."""
        upload = await self.open_for_parts(db, access, upload_id)
        if len(data) != self.expected_part_size(upload, number):
            raise InvalidInputError("The part has the wrong size", code="part_size_mismatch")
        actual = hashlib.sha256(data).digest()
        if actual != digest:
            raise InvalidInputError("The part checksum does not match", code="checksum_mismatch")
        async with self._area(db, upload) as area:
            etag = await area.bucket.upload_part(
                area.key(upload.id), upload.multipart_id, number, data
            )
        values = {
            "tenant_id": access.tenant_id,
            "upload_id": upload.id,
            "number": number,
            "size": len(data),
            "sha256": actual,
            "etag": etag,
        }
        await db.execute(
            insert(UploadPart)
            .values(**values)
            .on_conflict_do_update(
                index_elements=[UploadPart.upload_id, UploadPart.number],
                set_={"size": len(data), "sha256": actual, "etag": etag},
            )
        )
        return UploadPart(**values)

    async def complete(self, db: AsyncSession, access: OrgAccess, upload_id: UUID) -> Upload:
        """Assemble the parts and queue the checksum verification."""
        access.require(Role.EDITOR)
        access.require_active()
        upload = await self.get(db, access, upload_id)
        if upload.status in (UploadStatus.VERIFYING, UploadStatus.COMPLETED):
            return upload
        upload = await self.open_for_parts(db, access, upload_id)
        parts = await self.parts(db, upload)
        if [part.number for part in parts] != list(range(1, upload.part_count + 1)):
            raise ConflictError("Some parts are missing", code="parts_missing")
        async with self._area(db, upload) as area:
            await area.bucket.complete_multipart(
                area.key(upload.id),
                upload.multipart_id,
                [UploadedPart(part.number, part.etag) for part in parts],
            )
        upload.status = UploadStatus.VERIFYING
        await self._jobs.enqueue(
            db,
            JobRequest(
                kind="upload.verify",
                queue=MEDIA_CPU_QUEUE,
                idempotency_key=f"upload.verify:{upload.id}",
                tenant_id=access.tenant_id,
                payload={"upload_id": str(upload.id)},
            ),
        )
        return upload

    async def abort(self, db: AsyncSession, access: OrgAccess, upload_id: UUID) -> None:
        """Cancel an open upload and free its stored parts."""
        access.require(Role.EDITOR)
        upload = await self.get(db, access, upload_id)
        if upload.status == UploadStatus.ABORTED:
            return
        if upload.status != UploadStatus.OPEN:
            raise ConflictError("Only open uploads can be cancelled", code="upload_closed")
        async with self._area(db, upload) as area:
            await area.bucket.abort_multipart(area.key(upload.id), upload.multipart_id)
        upload.status = UploadStatus.ABORTED
        await self._record(db, access, "upload.abort", upload.id)

    @asynccontextmanager
    async def _area(self, db: AsyncSession, upload: Upload) -> AsyncIterator[UploadArea]:
        """Open the storage that receives an upload."""
        store = await self._stores.find(db, upload.tenant_id, upload.store_id)
        async with self._stores.open(upload.tenant_id, store) as area:
            yield area

    async def _record(
        self, db: AsyncSession, access: OrgAccess, action: str, upload_id: UUID
    ) -> None:
        """Audit an upload change."""
        await self._audit.record(
            db,
            AuditEntry(
                action,
                AuditResult.SUCCESS,
                tenant_id=access.tenant_id,
                actor_user_id=access.user_id,
                target_type="upload",
                target_id=str(upload_id),
            ),
        )
