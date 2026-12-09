from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query, status

from framevory_api.deps import Db, Member, ServicesDep
from framevory_api.routes.assets import asset_page
from framevory_api.storage_schemas import AssetPage

router = APIRouter(prefix="/orgs/{org_id}/favorites", tags=["favorites"])


@router.get("")
async def list_favorites(
    access: Member,
    services: ServicesDep,
    db: Db,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    cursor: UUID | None = None,
) -> AssetPage:
    """List the member's favorite assets, newest first."""
    assets = await services.favorites.list_assets(db, access, limit=limit + 1, before=cursor)
    return await asset_page(db, access.tenant_id, assets, limit)


@router.put("/{asset_id}", status_code=status.HTTP_204_NO_CONTENT)
async def add_favorite(asset_id: UUID, access: Member, services: ServicesDep, db: Db) -> None:
    """Mark an asset as a favorite."""
    await services.favorites.add(db, access, asset_id)


@router.delete("/{asset_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_favorite(asset_id: UUID, access: Member, services: ServicesDep, db: Db) -> None:
    """Remove a favorite mark."""
    await services.favorites.remove(db, access, asset_id)
