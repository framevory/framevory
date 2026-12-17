from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query, Request, Response, status
from fastapi.responses import StreamingResponse

from framevory.assets.models import Asset
from framevory.common.clock import utcnow
from framevory.common.errors import AuthenticationError, PermissionDeniedError
from framevory.media.models import DerivativeKind
from framevory.media.service import MediaService
from framevory.shares.models import ShareTarget
from framevory.shares.service import OpenShare, ShareRequest, ShareSummary
from framevory_api.deps import Db, Member, ServicesDep, client_ip
from framevory_api.library_schemas import (
    PublicAssetOut,
    PublicAssetPage,
    PublicShareOut,
    ShareCreate,
    ShareCreated,
    ShareOpenBody,
    ShareOut,
)
from framevory_api.routes.assets import (
    API_PATH,
    DERIVATIVE_RESPONSES,
    send_derivative,
    stream_original,
    stream_proxy,
)

router = APIRouter(prefix="/orgs/{org_id}/shares", tags=["shares"])
public_router = APIRouter(prefix="/public/shares", tags=["public shares"])

SHARE_COOKIE = "fv_share"
SHARE_COOKIE_PATH = f"{API_PATH}/public/shares"
PUBLIC_HEADERS = {"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"}
PUBLIC_ASSETS = f"{API_PATH}/public/shares/current/assets"


def share_out(summary: ShareSummary) -> ShareOut:
    """Describe a share link without its token."""
    share = summary.share
    if share.revoked_at is not None:
        state = "revoked"
    elif share.expires_at <= utcnow():
        state = "expired"
    else:
        state = "active"
    return ShareOut(
        id=share.id,
        target_type=ShareTarget(share.target_type),
        target_id=share.target_id,
        target_name=summary.target_name,
        status=state,
        has_password=share.password_hash is not None,
        allow_download=share.allow_download,
        expires_at=share.expires_at,
        revoked_at=share.revoked_at,
        open_count=share.open_count,
        last_opened_at=share.last_opened_at,
        created_by=share.created_by,
        created_at=share.created_at,
    )


@router.get("")
async def list_shares(access: Member, services: ServicesDep, db: Db) -> list[ShareOut]:
    """List the member's links, or every link for admins."""
    return [share_out(item) for item in await services.shares.list_shares(db, access)]


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_share(
    body: ShareCreate, access: Member, services: ServicesDep, db: Db
) -> ShareCreated:
    """Create a link; its address is returned once and cannot be shown again."""
    summary, token = await services.shares.create(
        db,
        access,
        ShareRequest(
            body.target_type,
            body.target_id,
            body.expires_in_days,
            body.password,
            body.allow_download,
        ),
    )
    return ShareCreated(**share_out(summary).model_dump(), url=services.public_link(f"/s#{token}"))


@router.delete("/{share_id}", status_code=status.HTTP_204_NO_CONTENT)
async def revoke_share(share_id: UUID, access: Member, services: ServicesDep, db: Db) -> None:
    """Stop a link at once; its creator and admins only."""
    await services.shares.revoke(db, access, share_id)


def _public_out(opened: OpenShare) -> PublicShareOut:
    """Describe what an opened link shows."""
    return PublicShareOut(
        target_type=ShareTarget(opened.share.target_type),
        name=opened.target_name,
        expires_at=opened.share.expires_at,
        allow_download=opened.downloads,
    )


def _public_asset(
    asset: Asset, versions: dict[tuple[UUID, str], str], opened: OpenShare
) -> PublicAssetOut:
    """Describe a shared asset with addresses that go through the link checks."""

    def url(kind: str) -> str | None:
        version = versions.get((asset.id, kind))
        return None if version is None else f"{PUBLIC_ASSETS}/{asset.id}/{kind}?v={version}"

    return PublicAssetOut(
        id=asset.id,
        name=asset.name,
        media_type=asset.media_type,
        width=asset.width,
        height=asset.height,
        duration_ms=asset.duration_ms,
        captured_at=asset.captured_at,
        thumbnail_url=url(DerivativeKind.THUMBNAIL),
        preview_url=url(DerivativeKind.PREVIEW),
        proxy_url=url(DerivativeKind.PROXY),
        download_url=f"{PUBLIC_ASSETS}/{asset.id}/download" if opened.downloads else None,
    )


async def current_share(request: Request, services: ServicesDep, db: Db) -> OpenShare:
    """Return the link that this browser opened, checked again."""
    value = request.cookies.get(SHARE_COOKIE)
    session = services.share_sessions.decode(value, utcnow()) if value else None
    if session is None:
        raise AuthenticationError("Open the link again", code="share_session_required")
    return await services.shares.resume(db, session)


CurrentShare = Annotated[OpenShare, Depends(current_share)]


@public_router.post("/session")
async def open_share(
    body: ShareOpenBody, request: Request, response: Response, services: ServicesDep, db: Db
) -> PublicShareOut:
    """Open a link with its token and password; the browser keeps a short session."""
    value = request.cookies.get(SHARE_COOKIE)
    current = services.share_sessions.decode(value, utcnow()) if value else None
    opened = await services.shares.open(db, body.token, body.password, client_ip(request), current)
    session = services.shares.session_for(opened)
    response.set_cookie(
        SHARE_COOKIE,
        services.share_sessions.encode(session),
        max_age=max(int((session.expires_at - utcnow()).total_seconds()), 0),
        path=SHARE_COOKIE_PATH,
        secure=services.secure_cookies,
        httponly=True,
        samesite="strict",
    )
    response.headers.update(PUBLIC_HEADERS)
    return _public_out(opened)


@public_router.delete("/session", status_code=status.HTTP_204_NO_CONTENT)
async def close_share(response: Response, services: ServicesDep) -> None:
    """Forget the link that this browser opened."""
    response.delete_cookie(
        SHARE_COOKIE, path=SHARE_COOKIE_PATH, secure=services.secure_cookies, httponly=True
    )


@public_router.get("/current")
async def get_current_share(opened: CurrentShare, response: Response) -> PublicShareOut:
    """Describe the link that this browser opened."""
    response.headers.update(PUBLIC_HEADERS)
    return _public_out(opened)


@public_router.get("/current/assets")
async def list_shared_assets(
    opened: CurrentShare,
    services: ServicesDep,
    db: Db,
    response: Response,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    cursor: UUID | None = None,
) -> PublicAssetPage:
    """List the assets of the opened link, as its creator may see them now."""
    assets = await services.shares.list_assets(db, opened, limit=limit + 1, before=cursor)
    page = assets[:limit]
    versions = await MediaService.current_derivatives(db, opened.share.tenant_id, page)
    response.headers.update(PUBLIC_HEADERS)
    return PublicAssetPage(
        items=[_public_asset(asset, versions, opened) for asset in page],
        next_cursor=page[-1].id if len(assets) > limit else None,
    )


async def _shared_derivative(
    asset_id: UUID,
    kind: DerivativeKind,
    opened: OpenShare,
    services: ServicesDep,
    db: Db,
    version: str | None,
    if_none_match: str | None,
) -> Response:
    """Send a generated image of a shared asset; browsers must check the link each time."""
    await services.shares.asset(db, opened, asset_id)
    response = await send_derivative(
        asset_id, kind, opened.access, services, db, version, if_none_match, cacheable=False
    )
    response.headers["Referrer-Policy"] = "no-referrer"
    return response


@public_router.get(
    "/current/assets/{asset_id}/thumbnail", response_class=Response, responses=DERIVATIVE_RESPONSES
)
async def shared_thumbnail(
    asset_id: UUID,
    opened: CurrentShare,
    services: ServicesDep,
    db: Db,
    v: Annotated[str | None, Query(max_length=16)] = None,
    if_none_match: Annotated[str | None, Header()] = None,
) -> Response:
    """Return the small JPEG of a shared asset."""
    return await _shared_derivative(
        asset_id, DerivativeKind.THUMBNAIL, opened, services, db, v, if_none_match
    )


@public_router.get(
    "/current/assets/{asset_id}/preview", response_class=Response, responses=DERIVATIVE_RESPONSES
)
async def shared_preview(
    asset_id: UUID,
    opened: CurrentShare,
    services: ServicesDep,
    db: Db,
    v: Annotated[str | None, Query(max_length=16)] = None,
    if_none_match: Annotated[str | None, Header()] = None,
) -> Response:
    """Return the large JPEG of a shared asset."""
    return await _shared_derivative(
        asset_id, DerivativeKind.PREVIEW, opened, services, db, v, if_none_match
    )


@public_router.get(
    "/current/assets/{asset_id}/download",
    response_class=StreamingResponse,
    responses={200: {"content": {"application/octet-stream": {}}}, 206: {}},
)
async def shared_download(
    asset_id: UUID,
    opened: CurrentShare,
    services: ServicesDep,
    db: Db,
    range_header: Annotated[str | None, Header(alias="Range")] = None,
) -> StreamingResponse:
    """Stream the original of a shared asset when the link allows downloads."""
    if not opened.downloads:
        raise PermissionDeniedError("This link does not allow downloads", code="share_no_download")
    await services.shares.asset(db, opened, asset_id)
    response = await stream_original(asset_id, opened.access, services, db, range_header)
    response.headers["Referrer-Policy"] = "no-referrer"
    return response


@public_router.get(
    "/current/assets/{asset_id}/proxy",
    response_class=StreamingResponse,
    responses={200: {"content": {"video/mp4": {}}}, 206: {}, 416: {}},
)
async def shared_proxy(
    asset_id: UUID,
    opened: CurrentShare,
    services: ServicesDep,
    db: Db,
    range_header: Annotated[str | None, Header(alias="Range")] = None,
) -> StreamingResponse:
    """Stream the preview video of a shared video."""
    await services.shares.asset(db, opened, asset_id)
    response = await stream_proxy(asset_id, opened.access, services, db, range_header)
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["Cache-Control"] = "private, no-store"
    return response
