from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query, status

from framevory.media.models import DuplicateKind
from framevory.media.service import MediaService
from framevory_api.deps import Db, Member, ServicesDep
from framevory_api.media_schemas import DuplicateOut, DuplicatePage
from framevory_api.routes.assets import asset_out

router = APIRouter(prefix="/orgs/{org_id}/duplicates", tags=["duplicates"])


@router.get("")
async def list_duplicates(
    access: Member,
    services: ServicesDep,
    db: Db,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    cursor: UUID | None = None,
) -> DuplicatePage:
    """List open duplicate candidates whose two assets the member may see."""
    pairs = await services.duplicates.list_open(db, access, limit=limit + 1, before=cursor)
    page = pairs[:limit]
    assets = [asset for pair in page for asset in (pair.first, pair.second)]
    versions = await MediaService.current_derivatives(db, access.tenant_id, assets)
    return DuplicatePage(
        items=[
            DuplicateOut(
                id=pair.candidate.id,
                kind=DuplicateKind(pair.candidate.kind),
                distance=pair.candidate.distance,
                first=asset_out(pair.first, versions),
                second=asset_out(pair.second, versions),
                created_at=pair.candidate.created_at,
            )
            for pair in page
        ],
        next_cursor=page[-1].candidate.id if len(pairs) > limit else None,
    )


@router.post("/{candidate_id}/dismiss", status_code=status.HTTP_204_NO_CONTENT)
async def dismiss_duplicate(
    candidate_id: UUID, access: Member, services: ServicesDep, db: Db
) -> None:
    """Mark two assets as different pictures."""
    await services.duplicates.dismiss(db, access, candidate_id)
