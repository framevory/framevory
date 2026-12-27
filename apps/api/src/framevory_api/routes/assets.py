import re
from collections.abc import AsyncIterator, Sequence
from contextlib import AsyncExitStack
from dataclasses import dataclass
from typing import Annotated
from urllib.parse import quote
from uuid import UUID

import anyio
from fastapi import APIRouter, Header, Query, Response, status
from fastapi.responses import StreamingResponse
from starlette.exceptions import HTTPException

from framevory.assets.models import Asset, AssetStatus
from framevory.collections.models import Collection
from framevory.collections.service import CollectionService
from framevory.common.errors import PermissionDeniedError
from framevory.common.ids import uuid7
from framevory.common.zip import ARCHIVE_TYPE
from framevory.media.models import DerivativeKind, Description, SegmentKind, Video, VideoSegment
from framevory.media.service import MediaService
from framevory.orgs.access import OrgAccess
from framevory.orgs.models import Role
from framevory.storage.ports import ByteRange
from framevory_api.archive import stream_originals
from framevory_api.deps import Db, Member, ServicesDep
from framevory_api.library_schemas import CaptionBody, NamedRef
from framevory_api.media_schemas import AssetDetailOut, DescriptionOut, SegmentOut, VideoOut
from framevory_api.services import Services
from framevory_api.storage_schemas import (
    AssetCountOut,
    AssetListQuery,
    AssetNeighborsOut,
    AssetOut,
    AssetPage,
    AssetSelectionQuery,
    CollectionRef,
    JoinedAssetIds,
)

router = APIRouter(prefix="/orgs/{org_id}/assets", tags=["assets"])

API_PATH = "/api/v1"
RANGE_PATTERN = re.compile(r"^bytes=(\d{0,19})-(\d{0,19})$")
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


@dataclass(frozen=True)
class AssetContext:
    """What the description of some assets needs: current derivatives and visible collections."""

    versions: dict[tuple[UUID, str], str]
    collections: dict[UUID, list[Collection]]


async def asset_context(db: Db, access: OrgAccess, assets: Sequence[Asset]) -> AssetContext:
    """Load the derivatives and the visible collections of some assets."""
    return AssetContext(
        await MediaService.current_derivatives(db, access.tenant_id, assets),
        await CollectionService.of_assets(db, access, {asset.id for asset in assets}),
    )


def _derivative_url(asset: Asset, kind: str, versions: dict[tuple[UUID, str], str]) -> str | None:
    """Return the cacheable address of a current derivative, if there is one."""
    version = versions.get((asset.id, kind))
    if version is None:
        return None
    return f"{API_PATH}/orgs/{asset.tenant_id}/assets/{asset.id}/{kind}?v={version}"


def _fields(asset: Asset, context: AssetContext) -> dict[str, object]:
    """Return the fields that every asset description shares."""
    versions = context.versions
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
        "duration_ms": asset.duration_ms,
        "captured_at": asset.captured_at,
        "thumbnail_url": _derivative_url(asset, DerivativeKind.THUMBNAIL, versions),
        "preview_url": _derivative_url(asset, DerivativeKind.PREVIEW, versions),
        "proxy_url": _derivative_url(asset, DerivativeKind.PROXY, versions),
        "collections": [
            CollectionRef.model_validate(item, from_attributes=True)
            for item in context.collections.get(asset.id, [])
        ],
        "modified_at": asset.modified_at,
        "created_at": asset.created_at,
        "updated_at": asset.updated_at,
    }


def asset_out(asset: Asset, context: AssetContext) -> AssetOut:
    """Describe an asset with the addresses of its derivatives and its collections."""
    return AssetOut.model_validate(_fields(asset, context))


def thumbnail_url(asset: Asset | None, versions: dict[tuple[UUID, str], str]) -> str | None:
    """Return the thumbnail address of an optional cover asset."""
    return None if asset is None else _derivative_url(asset, DerivativeKind.THUMBNAIL, versions)


async def asset_page(db: Db, access: OrgAccess, assets: Sequence[Asset], limit: int) -> AssetPage:
    """Describe one page of assets that was read with one extra row to find the next cursor."""
    page = assets[:limit]
    context = await asset_context(db, access, page)
    return AssetPage(
        items=[asset_out(asset, context) for asset in page],
        next_cursor=page[-1].id if len(assets) > limit else None,
    )


async def asset_outs(db: Db, access: OrgAccess, assets: Sequence[Asset]) -> list[AssetOut]:
    """Describe a short list of assets."""
    context = await asset_context(db, access, assets)
    return [asset_out(asset, context) for asset in assets]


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


def video_out(video: Video) -> VideoOut:
    """Describe the streams of a video and its transcript state."""
    return VideoOut.model_validate(video, from_attributes=True)


def keyframe_url(tenant_id: UUID, asset_id: UUID, segment_id: UUID) -> str:
    """Return the address of the keyframe of a scene."""
    return f"{API_PATH}/orgs/{tenant_id}/assets/{asset_id}/segments/{segment_id}/keyframe"


def segment_out(asset: Asset, segment: VideoSegment) -> SegmentOut:
    """Describe a scene or a stretch of speech with the address of its keyframe."""
    keyframe = None
    if segment.keyframe_key is not None:
        keyframe = keyframe_url(asset.tenant_id, asset.id, segment.id)
    data = segment.caption.get("data", {}) if segment.caption else {}
    return SegmentOut(
        id=segment.id,
        kind=SegmentKind(segment.kind),
        start_ms=segment.start_ms,
        end_ms=segment.end_ms,
        text=segment.text,
        description=data.get("description"),
        keyframe_url=keyframe,
    )


async def asset_detail(
    db: Db, services: Services, access: OrgAccess, asset: Asset
) -> AssetDetailOut:
    """Describe an asset with its metadata, description and what members organized around it."""
    context = await asset_context(db, access, [asset])
    description = await MediaService.description(db, asset)
    video = await MediaService.video(db, asset)
    policies = await services.policies.get(db, access.tenant_id)
    favorites = await services.favorites.marked(db, access, [asset.id])
    events = await services.events.of_asset(db, access, asset.id)
    people = await services.people.of_asset(db, access, asset.id)
    return AssetDetailOut.model_validate(
        {
            **_fields(asset, context),
            "orientation": asset.orientation,
            "latitude": float(asset.latitude) if asset.latitude is not None else None,
            "longitude": float(asset.longitude) if asset.longitude is not None else None,
            "indexed_at": asset.indexed_at,
            "description": description_out(description) if description else None,
            "video": video_out(video) if video else None,
            "caption": asset.caption,
            "caption_at": asset.caption_at,
            "revision": asset.revision,
            "favorite": asset.id in favorites,
            "download_allowed": policies.viewer_downloads or access.role != Role.VIEWER,
            "events": [NamedRef(id=item.id, name=item.name) for item in events],
            "people": [NamedRef(id=item.id, name=item.name) for item in people],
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


async def check_person_filter(
    db: Db, access: OrgAccess, services: Services, person_id: UUID | None
) -> None:
    """Refuse a person filter while the organization has people tags turned off."""
    if person_id is not None and not await services.people.enabled(db, access):
        raise PermissionDeniedError(
            "People tags are turned off in this organization", code="people_tags_disabled"
        )


@router.get("")
async def list_assets(
    query: Annotated[AssetListQuery, Query()], access: Member, services: ServicesDep, db: Db
) -> AssetPage:
    """List the assets the member may see; without a selection all of them, newest first."""
    await check_person_filter(db, access, services, query.person_id)
    assets = await services.assets.list_assets(
        db, access, query.domain(), limit=query.limit + 1, after=query.cursor
    )
    return await asset_page(db, access, assets, query.limit)


@router.get("/count")
async def count_assets(
    query: Annotated[AssetSelectionQuery, Query()], access: Member, services: ServicesDep, db: Db
) -> AssetCountOut:
    """Count the assets of a selection that the member may see."""
    await check_person_filter(db, access, services, query.person_id)
    return AssetCountOut(count=await services.assets.count(db, access, query.domain()))


@router.get(
    "/archive",
    response_class=StreamingResponse,
    responses={200: {"content": {ARCHIVE_TYPE: {}}}},
)
async def download_assets(
    ids: Annotated[JoinedAssetIds, Query(description="Asset ids, separated by commas")],
    access: Member,
    services: ServicesDep,
    db: Db,
) -> StreamingResponse:
    """Stream the originals of many assets as one ZIP file after checking access again."""
    policies = await services.policies.get(db, access.tenant_id)
    policies.require_download(access)
    groups = await services.assets.by_source(db, access, ids)
    slug = await services.sources.org_slug(db, access.tenant_id)
    headers = {
        "Cache-Control": "private, no-store",
        "Content-Disposition": content_disposition(f"{slug}-files.zip"),
        "X-Content-Type-Options": "nosniff",
    }
    return stream_originals(services, access.tenant_id, slug, groups, headers)


@router.get("/{asset_id}")
async def get_asset(
    asset_id: UUID, access: Member, services: ServicesDep, db: Db
) -> AssetDetailOut:
    """Return one asset with its metadata and description."""
    return await asset_detail(db, services, access, await services.assets.get(db, access, asset_id))


@router.get("/{asset_id}/neighbors")
async def asset_neighbors(
    asset_id: UUID,
    query: Annotated[AssetSelectionQuery, Query()],
    access: Member,
    services: ServicesDep,
    db: Db,
) -> AssetNeighborsOut:
    """Return the assets before and after an asset in a selection."""
    await check_person_filter(db, access, services, query.person_id)
    previous, following = await services.assets.neighbors(db, access, asset_id, query.domain())
    return AssetNeighborsOut(previous=previous, next=following)


@router.patch("/{asset_id}")
async def edit_asset(
    asset_id: UUID, body: CaptionBody, access: Member, services: ServicesDep, db: Db
) -> AssetDetailOut:
    """Replace the human caption; refused when someone changed the asset since that revision."""
    asset = await services.media.edit_caption(db, access, asset_id, body.revision, body.caption)
    return await asset_detail(db, services, access, asset)


@router.post("/{asset_id}/reindex", status_code=status.HTTP_202_ACCEPTED)
async def reindex_asset(
    asset_id: UUID, access: Member, services: ServicesDep, db: Db
) -> AssetDetailOut:
    """Decode and describe an asset again."""
    asset = await services.media.reindex(db, access, asset_id)
    return await asset_detail(db, services, access, asset)


async def send_derivative(
    asset_id: UUID,
    kind: DerivativeKind,
    access: OrgAccess,
    services: Services,
    db: Db,
    version: str | None,
    if_none_match: str | None,
    *,
    cacheable: bool = True,
) -> Response:
    """Send a generated image after checking access; unchanged images are not sent again."""
    derivative = await services.media.derivative(db, access, asset_id, kind)
    etag = f'"{derivative.version}"'
    immutable = cacheable and version == derivative.version
    headers = {
        **DERIVATIVE_HEADERS,
        "ETag": etag,
        "Cache-Control": IMMUTABLE if immutable else REVALIDATE,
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
    return await send_derivative(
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
    return await send_derivative(
        asset_id, DerivativeKind.PREVIEW, access, services, db, v, if_none_match
    )


@router.get("/{asset_id}/segments")
async def list_segments(
    asset_id: UUID,
    access: Member,
    services: ServicesDep,
    db: Db,
    kind: SegmentKind | None = None,
) -> list[SegmentOut]:
    """List the scenes and speech of a video in time order."""
    asset = await services.assets.get(db, access, asset_id)
    segments = await services.media.segments(db, access, asset_id, kind)
    return [segment_out(asset, segment) for segment in segments]


@router.get(
    "/{asset_id}/segments/{segment_id}/keyframe",
    response_class=Response,
    responses=DERIVATIVE_RESPONSES,
)
async def segment_keyframe(
    asset_id: UUID,
    segment_id: UUID,
    access: Member,
    services: ServicesDep,
    db: Db,
    if_none_match: Annotated[str | None, Header()] = None,
) -> Response:
    """Return the keyframe of a scene; a new version of the video gets new scene ids."""
    segment = await services.media.keyframe(db, access, asset_id, segment_id)
    etag = f'"{segment.version}-{segment.position}"'
    headers = {**DERIVATIVE_HEADERS, "ETag": etag, "Cache-Control": IMMUTABLE}
    if if_none_match == etag or segment.keyframe_key is None:
        return Response(status_code=status.HTTP_304_NOT_MODIFIED, headers=headers)
    data = b"".join([chunk async for chunk in services.managed.bucket.stream(segment.keyframe_key)])
    return Response(data, media_type="image/jpeg", headers=headers)


@router.get(
    "/{asset_id}/proxy",
    response_class=StreamingResponse,
    responses={200: {"content": {"video/mp4": {}}}, 206: {}, 416: {}},
)
async def asset_proxy(
    asset_id: UUID,
    access: Member,
    services: ServicesDep,
    db: Db,
    range_header: Annotated[str | None, Header(alias="Range")] = None,
) -> StreamingResponse:
    """Stream the preview video of a video, in byte ranges for the player."""
    return await stream_proxy(asset_id, access, services, db, range_header)


async def stream_proxy(
    asset_id: UUID,
    access: OrgAccess,
    services: Services,
    db: Db,
    range_header: str | None,
) -> StreamingResponse:
    """Stream the preview video of a visible asset from managed storage."""
    derivative = await services.media.derivative(db, access, asset_id, DerivativeKind.PROXY)
    byte_range = parse_range(range_header, derivative.size)
    headers = {
        **DERIVATIVE_HEADERS,
        "Accept-Ranges": "bytes",
        "ETag": f'"{derivative.version}"',
        "Cache-Control": REVALIDATE,
    }
    if byte_range is None:
        headers["Content-Length"] = str(derivative.size)
        status_code = status.HTTP_200_OK
    else:
        end = derivative.size - 1 if byte_range.end is None else byte_range.end
        headers["Content-Length"] = str(end - byte_range.start + 1)
        headers["Content-Range"] = f"bytes {byte_range.start}-{end}/{derivative.size}"
        status_code = status.HTTP_206_PARTIAL_CONTENT
    return StreamingResponse(
        services.managed.bucket.stream(derivative.key, byte_range),
        status_code=status_code,
        media_type=derivative.media_type,
        headers=headers,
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
    policies = await services.policies.get(db, access.tenant_id)
    policies.require_download(access)
    return await stream_original(asset_id, access, services, db, range_header)


async def stream_original(
    asset_id: UUID,
    access: OrgAccess,
    services: Services,
    db: Db,
    range_header: str | None,
) -> StreamingResponse:
    """Stream the original file of a visible asset from its source and meter the bytes sent."""
    asset, source = await services.assets.get_with_source(db, access, asset_id)
    slug = await services.sources.org_slug(db, access.tenant_id)
    stack = AsyncExitStack()
    try:
        reader = await stack.enter_async_context(services.sources.open_reader(source, slug))
        info = await reader.stat(asset.external_id)
        byte_range = parse_range(range_header, info.size)
        chunks = aiter(reader.open_stream(asset.external_id, byte_range))
        first = await anext(chunks, b"")
    except BaseException:
        await stack.aclose()
        raise

    async def body() -> AsyncIterator[bytes]:
        sent = 0
        try:
            if first:
                sent += len(first)
                yield first
            async for chunk in chunks:
                sent += len(chunk)
                yield chunk
        finally:
            with anyio.CancelScope(shield=True):
                await stack.aclose()
                await services.quotas.record_egress(
                    services.session_factory, access.tenant_id, sent, str(uuid7())
                )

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
