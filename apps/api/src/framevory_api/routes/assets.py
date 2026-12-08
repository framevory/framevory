import re
from collections.abc import AsyncIterator
from contextlib import AsyncExitStack
from typing import Annotated
from urllib.parse import quote
from uuid import UUID

from fastapi import APIRouter, Header, Query, Response, status
from fastapi.responses import StreamingResponse
from starlette.exceptions import HTTPException

from framevory.assets.models import Asset, AssetStatus
from framevory.media.models import DerivativeKind, Description
from framevory.media.service import MediaService
from framevory.storage.ports import ByteRange
from framevory_api.deps import Db, Member, ServicesDep
from framevory_api.media_schemas import AssetDetailOut, DescriptionOut
from framevory_api.storage_schemas import AssetOut, AssetPage

router = APIRouter(prefix="/orgs/{org_id}/assets", tags=["assets"])

API_PATH = "/api/v1"
RANGE_PATTERN = re.compile(r"^bytes=(\d*)-(\d*)$")
DOWNLOAD_HEADERS = {
    "Cache-Control": "private, no-store",
    "Content-Security-Policy": "default-src 'none'; sandbox",
    "X-Content-Type-Options": "nosniff",
    "Accept-Ranges": "bytes",
}
DERIVATIVE_HEADERS = {
    "Content-Security-Policy": "default-src 'none'; sandbox",
    "X-Content-Type-Options": "nosniff",
}
IMMUTABLE = "private, max-age=31536000, immutable"
REVALIDATE = "private, no-cache"


def _derivative_url(asset: Asset, kind: str, versions: dict[tuple[UUID, str], str]) -> str | None:
    """Return the cacheable address of a current derivative, if there is one."""
    version = versions.get((asset.id, kind))
    if version is None:
        return None
    return f"{API_PATH}/orgs/{asset.tenant_id}/assets/{asset.id}/{kind}?v={version}"


def _fields(asset: Asset, versions: dict[tuple[UUID, str], str]) -> dict[str, object]:
    """Return the fields that every asset description shares."""
    return {
        "id": asset.id,
        "source_id": asset.source_id,
        "name": asset.name,
        "media_type": asset.media_type,
        "size": asset.size,
        "sha256": asset.sha256.hex() if asset.sha256 else None,
        "status": AssetStatus(asset.status),
        "error_code": asset.error_code,
        "width": asset.width,
        "height": asset.height,
        "captured_at": asset.captured_at,
        "thumbnail_url": _derivative_url(asset, DerivativeKind.THUMBNAIL, versions),
        "preview_url": _derivative_url(asset, DerivativeKind.PREVIEW, versions),
        "modified_at": asset.modified_at,
        "created_at": asset.created_at,
        "updated_at": asset.updated_at,
    }


def asset_out(asset: Asset, versions: dict[tuple[UUID, str], str]) -> AssetOut:
    """Describe an asset with the addresses of its current derivatives."""
    return AssetOut.model_validate(_fields(asset, versions))


def description_out(description: Description) -> DescriptionOut:
    """Describe what the vision provider saw."""
    data = description.data
    return DescriptionOut(
        description=str(data.get("description", "")),
        objects=list(data.get("objects", [])),
        actions=list(data.get("actions", [])),
        tags=list(data.get("tags", [])),
        colors=list(data.get("colors", [])),
        setting=data.get("setting"),
        visible_text=list(data.get("visible_text", [])),
        uncertainty=list(data.get("uncertainty", [])),
        language=description.language,
        provider=description.provider,
        model=description.model,
        prompt_version=description.prompt_version,
        created_at=description.created_at,
        updated_at=description.updated_at,
    )


async def asset_detail(db: Db, asset: Asset) -> AssetDetailOut:
    """Describe an asset with its metadata and current description."""
    versions = await MediaService.current_derivatives(db, asset.tenant_id, [asset])
    description = await MediaService.description(db, asset)
    return AssetDetailOut.model_validate(
        {
            **_fields(asset, versions),
            "orientation": asset.orientation,
            "latitude": float(asset.latitude) if asset.latitude is not None else None,
            "longitude": float(asset.longitude) if asset.longitude is not None else None,
            "indexed_at": asset.indexed_at,
            "description": description_out(description) if description else None,
        }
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
    versions = await MediaService.current_derivatives(db, access.tenant_id, page)
    return AssetPage(
        items=[asset_out(asset, versions) for asset in page],
        next_cursor=page[-1].id if len(assets) > limit else None,
    )


@router.get("/{asset_id}")
async def get_asset(
    asset_id: UUID, access: Member, services: ServicesDep, db: Db
) -> AssetDetailOut:
    """Return one asset with its metadata and description."""
    return await asset_detail(db, await services.assets.get(db, access, asset_id))


@router.post("/{asset_id}/reindex", status_code=status.HTTP_202_ACCEPTED)
async def reindex_asset(
    asset_id: UUID, access: Member, services: ServicesDep, db: Db
) -> AssetDetailOut:
    """Decode and describe an asset again."""
    return await asset_detail(db, await services.media.reindex(db, access, asset_id))


async def _derivative(
    asset_id: UUID,
    kind: DerivativeKind,
    access: Member,
    services: ServicesDep,
    db: Db,
    version: str | None,
    if_none_match: str | None,
) -> Response:
    """Send a generated image after checking access; unchanged images are not sent again."""
    derivative = await services.media.derivative(db, access, asset_id, kind)
    etag = f'"{derivative.version}"'
    headers = {
        **DERIVATIVE_HEADERS,
        "ETag": etag,
        "Cache-Control": IMMUTABLE if version == derivative.version else REVALIDATE,
    }
    if if_none_match == etag:
        return Response(status_code=status.HTTP_304_NOT_MODIFIED, headers=headers)
    data = b"".join([chunk async for chunk in services.managed.bucket.stream(derivative.key)])
    return Response(data, media_type=derivative.media_type, headers=headers)


DERIVATIVE_RESPONSES: dict[int | str, dict[str, object]] = {
    200: {"content": {"image/jpeg": {}}},
    304: {"description": "Not modified"},
}


@router.get("/{asset_id}/thumbnail", response_class=Response, responses=DERIVATIVE_RESPONSES)
async def asset_thumbnail(
    asset_id: UUID,
    access: Member,
    services: ServicesDep,
    db: Db,
    v: Annotated[str | None, Query(max_length=16)] = None,
    if_none_match: Annotated[str | None, Header()] = None,
) -> Response:
    """Return the small JPEG of an asset."""
    return await _derivative(
        asset_id, DerivativeKind.THUMBNAIL, access, services, db, v, if_none_match
    )


@router.get("/{asset_id}/preview", response_class=Response, responses=DERIVATIVE_RESPONSES)
async def asset_preview(
    asset_id: UUID,
    access: Member,
    services: ServicesDep,
    db: Db,
    v: Annotated[str | None, Query(max_length=16)] = None,
    if_none_match: Annotated[str | None, Header()] = None,
) -> Response:
    """Return the large JPEG of an asset."""
    return await _derivative(
        asset_id, DerivativeKind.PREVIEW, access, services, db, v, if_none_match
    )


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
