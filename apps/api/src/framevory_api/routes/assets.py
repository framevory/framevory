import re
from collections.abc import AsyncIterator
from contextlib import AsyncExitStack
from typing import Annotated
from urllib.parse import quote
from uuid import UUID

from fastapi import APIRouter, Header, Query, status
from fastapi.responses import StreamingResponse
from starlette.exceptions import HTTPException

from framevory.assets.models import Asset, AssetStatus
from framevory.storage.ports import ByteRange
from framevory_api.deps import Db, Member, ServicesDep
from framevory_api.storage_schemas import AssetOut, AssetPage

router = APIRouter(prefix="/orgs/{org_id}/assets", tags=["assets"])

RANGE_PATTERN = re.compile(r"^bytes=(\d*)-(\d*)$")
DOWNLOAD_HEADERS = {
    "Cache-Control": "private, no-store",
    "Content-Security-Policy": "default-src 'none'; sandbox",
    "X-Content-Type-Options": "nosniff",
    "Accept-Ranges": "bytes",
}


def asset_out(asset: Asset) -> AssetOut:
    """Describe an asset."""
    return AssetOut(
        id=asset.id,
        source_id=asset.source_id,
        name=asset.name,
        media_type=asset.media_type,
        size=asset.size,
        sha256=asset.sha256.hex() if asset.sha256 else None,
        status=AssetStatus(asset.status),
        modified_at=asset.modified_at,
        created_at=asset.created_at,
        updated_at=asset.updated_at,
    )


def parse_range(header: str | None, size: int) -> ByteRange | None:
    """Return the single byte range of a Range header; other forms send the whole file."""
    match = RANGE_PATTERN.match(header or "")
    if match is None or (not match[1] and not match[2]):
        return None
    if match[1]:
        start = int(match[1])
        end = min(int(match[2]), size - 1) if match[2] else size - 1
    else:
        start = max(size - int(match[2]), 0)
        end = size - 1
    if start >= size or start > end:
        raise HTTPException(
            status.HTTP_416_RANGE_NOT_SATISFIABLE,
            "The range is outside the file",
            headers={"Content-Range": f"bytes */{size}"},
        )
    return ByteRange(start, end)


def content_disposition(name: str) -> str:
    """Build an attachment header with an ASCII fallback and the UTF-8 name."""
    fallback = "".join(
        char if 32 <= ord(char) < 127 and char not in '"\\' else "_" for char in name
    )
    return f"attachment; filename=\"{fallback}\"; filename*=UTF-8''{quote(name, safe='')}"


@router.get("")
async def list_assets(
    access: Member,
    services: ServicesDep,
    db: Db,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    cursor: UUID | None = None,
    source_id: UUID | None = None,
    status_filter: Annotated[AssetStatus | None, Query(alias="status")] = None,
) -> AssetPage:
    """List the assets the member may see, newest first."""
    assets = await services.assets.list_assets(
        db,
        access,
        limit=limit + 1,
        before=cursor,
        source_id=source_id,
        status=status_filter,
    )
    page = assets[:limit]
    return AssetPage(
        items=[asset_out(asset) for asset in page],
        next_cursor=page[-1].id if len(assets) > limit else None,
    )


@router.get("/{asset_id}")
async def get_asset(asset_id: UUID, access: Member, services: ServicesDep, db: Db) -> AssetOut:
    """Return one asset."""
    return asset_out(await services.assets.get(db, access, asset_id))


@router.get(
    "/{asset_id}/download",
    response_class=StreamingResponse,
    responses={200: {"content": {"application/octet-stream": {}}}, 206: {}},
)
async def download_asset(
    asset_id: UUID,
    access: Member,
    services: ServicesDep,
    db: Db,
    range_header: Annotated[str | None, Header(alias="Range")] = None,
) -> StreamingResponse:
    """Stream the original file from its source after checking access again."""
    asset, source = await services.assets.get_with_source(db, access, asset_id)
    slug = await services.sources.org_slug(db, access.tenant_id)
    stack = AsyncExitStack()
    try:
        reader = await stack.enter_async_context(services.sources.open_reader(source, slug))
        info = await reader.stat(asset.external_id)
        byte_range = parse_range(range_header, info.size)
    except BaseException:
        await stack.aclose()
        raise

    async def body() -> AsyncIterator[bytes]:
        try:
            async for chunk in reader.open_stream(asset.external_id, byte_range):
                yield chunk
        finally:
            await stack.aclose()

    headers = dict(DOWNLOAD_HEADERS)
    headers["Content-Disposition"] = content_disposition(asset.name)
    if byte_range is None:
        headers["Content-Length"] = str(info.size)
        status_code = status.HTTP_200_OK
    else:
        end = info.size - 1 if byte_range.end is None else byte_range.end
        headers["Content-Length"] = str(end - byte_range.start + 1)
        headers["Content-Range"] = f"bytes {byte_range.start}-{end}/{info.size}"
        status_code = status.HTTP_206_PARTIAL_CONTENT
    return StreamingResponse(
        body(),
        status_code=status_code,
        media_type=asset.media_type or "application/octet-stream",
        headers=headers,
    )


@router.delete("/{asset_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_asset(asset_id: UUID, access: Member, services: ServicesDep, db: Db) -> None:
    """Move an uploaded asset to the trash."""
    await services.assets.delete(db, access, asset_id)
