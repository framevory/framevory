from collections.abc import AsyncIterator
from typing import Annotated
from uuid import UUID

import anyio
from fastapi import APIRouter, Header, status
from fastapi.responses import StreamingResponse

from framevory.exports.models import OrganizationExport
from framevory.orgs.models import Role
from framevory_api.deps import Db, Member, ServicesDep
from framevory_api.export_schemas import ExportOut
from framevory_api.routes.assets import DOWNLOAD_HEADERS, content_disposition, parse_range

router = APIRouter(prefix="/orgs/{org_id}/exports", tags=["exports"])


def export_out(export: OrganizationExport) -> ExportOut:
    """Describe an export for the API."""
    return ExportOut.model_validate(export, from_attributes=True)


@router.post("", status_code=status.HTTP_202_ACCEPTED)
async def start_export(access: Member, services: ServicesDep, db: Db) -> ExportOut:
    """Start an export of the organization, or return the one in progress; admins only."""
    access.require(Role.ADMIN)
    export = await services.exports.start(db, access.tenant_id, user_id=access.user_id)
    return export_out(export)


@router.get("")
async def list_exports(access: Member, services: ServicesDep, db: Db) -> list[ExportOut]:
    """Return the latest exports of the organization; admins only."""
    access.require(Role.ADMIN)
    return [export_out(item) for item in await services.exports.list_exports(db, access.tenant_id)]


@router.get("/{export_id}/download")
async def download_export(
    export_id: UUID,
    access: Member,
    services: ServicesDep,
    db: Db,
    range_header: Annotated[str | None, Header(alias="Range")] = None,
) -> StreamingResponse:
    """Stream a finished export archive; admins only."""
    access.require(Role.ADMIN)
    export, key = await services.exports.download(db, access.tenant_id, export_id, access.user_id)
    slug = await services.sources.org_slug(db, access.tenant_id)
    bucket = services.managed.bucket
    size, _, _ = await bucket.head(key)
    byte_range = parse_range(range_header, size)
    chunks = bucket.stream(key, byte_range)
    first = await anext(chunks, b"")

    async def body() -> AsyncIterator[bytes]:
        try:
            if first:
                yield first
            async for chunk in chunks:
                yield chunk
        finally:
            with anyio.CancelScope(shield=True):
                await chunks.aclose()

    headers = dict(DOWNLOAD_HEADERS)
    stamp = export.created_at.date().isoformat()
    headers["Content-Disposition"] = content_disposition(f"framevory-{slug}-{stamp}.zip")
    if byte_range is None:
        headers["Content-Length"] = str(size)
        status_code = status.HTTP_200_OK
    else:
        end = size - 1 if byte_range.end is None else byte_range.end
        headers["Content-Length"] = str(end - byte_range.start + 1)
        headers["Content-Range"] = f"bytes {byte_range.start}-{end}/{size}"
        status_code = status.HTTP_206_PARTIAL_CONTENT
    return StreamingResponse(
        body(), status_code=status_code, media_type="application/zip", headers=headers
    )
