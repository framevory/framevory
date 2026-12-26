import base64
import binascii
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Header, Path, Query, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from framevory.common.errors import InvalidInputError
from framevory.uploads.models import Upload, UploadStatus
from framevory.uploads.service import UploadRequest
from framevory_api.deps import Db, Member, ServicesDep
from framevory_api.services import Services
from framevory_api.storage_schemas import (
    UploadCreate,
    UploadOut,
    UploadPage,
    UploadPartOut,
    UploadRecordOut,
)

router = APIRouter(prefix="/orgs/{org_id}/uploads", tags=["uploads"])

BINARY_BODY = {
    "requestBody": {
        "required": True,
        "content": {"application/octet-stream": {"schema": {"type": "string", "format": "binary"}}},
    }
}


class PartTooLargeError(InvalidInputError):
    """The request body is longer than the part it should contain."""

    code = "part_size_mismatch"


def parse_sha256_digest(header: str | None) -> bytes:
    """Read the sha-256 value of an RFC 9530 Content-Digest header."""
    for item in (header or "").split(","):
        algorithm, _, value = item.strip().partition("=")
        if algorithm.strip().lower() == "sha-256" and value.startswith(":") and value.endswith(":"):
            try:
                digest = base64.b64decode(value[1:-1], validate=True)
            except (binascii.Error, ValueError):
                break
            if len(digest) == 32:
                return digest
    raise InvalidInputError(
        "Send the part's SHA-256 in a Content-Digest header", code="digest_required"
    )


async def _upload_out(services: Services, db: AsyncSession, upload: Upload) -> UploadOut:
    """Describe an upload with the parts stored so far."""
    parts = await services.uploads.parts(db, upload)
    return UploadOut(
        id=upload.id,
        name=upload.name,
        size=upload.size,
        part_size=upload.part_size,
        part_count=upload.part_count,
        status=UploadStatus(upload.status),
        error_code=upload.error_code,
        asset_id=upload.asset_id,
        expires_at=upload.expires_at,
        received_parts=[part.number for part in parts],
    )


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_upload(
    body: UploadCreate, access: Member, services: ServicesDep, db: Db
) -> UploadOut:
    """Start a resumable upload; the same idempotency key returns the same upload."""
    upload = await services.uploads.create(
        db,
        access,
        UploadRequest(
            name=body.name,
            size=body.size,
            media_type=body.media_type,
            sha256=bytes.fromhex(body.sha256),
            idempotency_key=body.idempotency_key,
        ),
    )
    return await _upload_out(services, db, upload)


@router.get("")
async def list_uploads(
    access: Member,
    services: ServicesDep,
    db: Db,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    cursor: UUID | None = None,
) -> UploadPage:
    """List the member's own uploads, newest first."""
    records = await services.uploads.history(db, access, limit=limit + 1, before=cursor)
    page = records[:limit]
    return UploadPage(
        items=[
            UploadRecordOut(
                id=upload.id,
                name=upload.name,
                size=upload.size,
                status=UploadStatus(upload.status),
                error_code=upload.error_code,
                asset_id=asset_id,
                created_at=upload.created_at,
            )
            for upload, asset_id in page
        ],
        next_cursor=page[-1][0].id if len(records) > limit else None,
    )


@router.get("/{upload_id}")
async def get_upload(upload_id: UUID, access: Member, services: ServicesDep, db: Db) -> UploadOut:
    """Return the state of an upload, to resume it or to wait for verification."""
    return await _upload_out(services, db, await services.uploads.get(db, access, upload_id))


@router.put("/{upload_id}/parts/{number}", openapi_extra=BINARY_BODY)
async def put_part(
    upload_id: UUID,
    number: Annotated[int, Path(ge=1, le=10_000)],
    request: Request,
    access: Member,
    services: ServicesDep,
    db: Db,
    content_digest: Annotated[str | None, Header()] = None,
) -> UploadPartOut:
    """Store one part; the body is the raw bytes and Content-Digest carries its SHA-256."""
    digest = parse_sha256_digest(content_digest)
    upload = await services.uploads.open_for_parts(db, access, upload_id)
    limit = services.uploads.expected_part_size(upload, number)
    data = bytearray()
    async for chunk in request.stream():
        data += chunk
        if len(data) > limit:
            raise PartTooLargeError("The part is larger than expected")
    part = await services.uploads.put_part(db, access, upload_id, number, bytes(data), digest)
    return UploadPartOut(number=part.number, size=part.size)


@router.post("/{upload_id}/complete", status_code=status.HTTP_202_ACCEPTED)
async def complete_upload(
    upload_id: UUID, access: Member, services: ServicesDep, db: Db
) -> UploadOut:
    """Assemble the parts and start the checksum verification."""
    upload = await services.uploads.complete(db, access, upload_id)
    return await _upload_out(services, db, upload)


@router.delete("/{upload_id}", status_code=status.HTTP_204_NO_CONTENT)
async def abort_upload(upload_id: UUID, access: Member, services: ServicesDep, db: Db) -> None:
    """Cancel an open upload."""
    await services.uploads.abort(db, access, upload_id)
