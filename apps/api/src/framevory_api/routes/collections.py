from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query, status

from framevory.collections.models import CollectionColor
from framevory.collections.service import CollectionSummary
from framevory.media.service import MediaService
from framevory.orgs.access import OrgAccess
from framevory.orgs.models import Role
from framevory_api.deps import Db, Member, ServicesDep
from framevory_api.library_schemas import (
    CollectionAccessBody,
    CollectionOut,
    CollectionPatch,
    CollectionWrite,
)
from framevory_api.routes.assets import asset_page, thumbnail_url
from framevory_api.storage_schemas import AssetIdsBody, AssetPage

router = APIRouter(prefix="/orgs/{org_id}/collections", tags=["collections"])


async def collection_outs(
    db: Db, access: OrgAccess, summaries: list[CollectionSummary]
) -> list[CollectionOut]:
    """Describe collections with their cover thumbnails."""
    covers = [cover for item in summaries for cover in item.covers]
    versions = await MediaService.current_derivatives(db, access.tenant_id, covers)
    return [
        CollectionOut(
            id=item.collection.id,
            name=item.collection.name,
            description=item.collection.description,
            color=CollectionColor(item.collection.color),
            restricted=item.collection.restricted,
            asset_count=item.asset_count,
            cover_urls=[
                url for cover in item.covers if (url := thumbnail_url(cover, versions)) is not None
            ],
            can_manage=access.role == Role.ADMIN
            or (access.role == Role.EDITOR and item.collection.created_by == access.user_id),
            created_at=item.collection.created_at,
            updated_at=item.collection.updated_at,
        )
        for item in summaries
    ]


async def _one(
    db: Db, access: OrgAccess, services: ServicesDep, collection_id: UUID
) -> CollectionOut:
    """Describe one collection."""
    summary = await services.collections.summary(db, access, collection_id)
    return (await collection_outs(db, access, [summary]))[0]


@router.get("")
async def list_collections(access: Member, services: ServicesDep, db: Db) -> list[CollectionOut]:
    """List the collections the member may see."""
    return await collection_outs(
        db, access, await services.collections.list_collections(db, access)
    )


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_collection(
    body: CollectionWrite, access: Member, services: ServicesDep, db: Db
) -> CollectionOut:
    """Create a collection, with assets if some are given; editors and admins only."""
    collection = await services.collections.create(
        db, access, body.name, body.description, body.color
    )
    if body.asset_ids:
        await services.collections.add_assets(db, access, collection.id, body.asset_ids)
    return await _one(db, access, services, collection.id)


@router.get("/{collection_id}")
async def get_collection(
    collection_id: UUID, access: Member, services: ServicesDep, db: Db
) -> CollectionOut:
    """Return one collection."""
    return await _one(db, access, services, collection_id)


@router.patch("/{collection_id}")
async def update_collection(
    collection_id: UUID, body: CollectionPatch, access: Member, services: ServicesDep, db: Db
) -> CollectionOut:
    """Change the name, text or color of a collection; its creator and admins only."""
    await services.collections.update(
        db,
        access,
        collection_id,
        name=body.name,
        description=body.description,
        color=body.color,
    )
    return await _one(db, access, services, collection_id)


@router.delete("/{collection_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_collection(
    collection_id: UUID, access: Member, services: ServicesDep, db: Db
) -> None:
    """Delete a collection; its assets stay in the library."""
    await services.collections.delete(db, access, collection_id)


@router.get("/{collection_id}/access")
async def get_collection_access(
    collection_id: UUID, access: Member, services: ServicesDep, db: Db
) -> CollectionAccessBody:
    """Return whether a collection is restricted and to which groups; admins only."""
    access.require(Role.ADMIN)
    collection = await services.collections.get(db, access, collection_id)
    groups = await services.collections.group_ids(db, access, collection_id)
    return CollectionAccessBody(restricted=collection.restricted, group_ids=groups)


@router.put("/{collection_id}/access")
async def set_collection_access(
    collection_id: UUID, body: CollectionAccessBody, access: Member, services: ServicesDep, db: Db
) -> CollectionAccessBody:
    """Restrict a collection to some groups or open it again; admins only."""
    collection = await services.collections.set_access(
        db, access, collection_id, restricted=body.restricted, group_ids=body.group_ids
    )
    groups = await services.collections.group_ids(db, access, collection_id)
    return CollectionAccessBody(restricted=collection.restricted, group_ids=groups)


@router.get("/{collection_id}/assets")
async def list_collection_assets(
    collection_id: UUID,
    access: Member,
    services: ServicesDep,
    db: Db,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    cursor: UUID | None = None,
) -> AssetPage:
    """List the visible assets of a collection, newest first."""
    assets = await services.collections.list_assets(
        db, access, collection_id, limit=limit + 1, before=cursor
    )
    return await asset_page(db, access, assets, limit)


@router.post("/{collection_id}/assets", status_code=status.HTTP_204_NO_CONTENT)
async def add_collection_assets(
    collection_id: UUID, body: AssetIdsBody, access: Member, services: ServicesDep, db: Db
) -> None:
    """Put many assets in a collection; editors and admins only."""
    await services.collections.add_assets(db, access, collection_id, body.asset_ids)


@router.post("/{collection_id}/assets/remove", status_code=status.HTTP_204_NO_CONTENT)
async def remove_collection_assets(
    collection_id: UUID, body: AssetIdsBody, access: Member, services: ServicesDep, db: Db
) -> None:
    """Take many assets out of a collection; editors and admins only."""
    await services.collections.remove_assets(db, access, collection_id, body.asset_ids)


@router.put("/{collection_id}/assets/{asset_id}", status_code=status.HTTP_204_NO_CONTENT)
async def add_collection_asset(
    collection_id: UUID, asset_id: UUID, access: Member, services: ServicesDep, db: Db
) -> None:
    """Put an asset in a collection; editors and admins only."""
    await services.collections.add_assets(db, access, collection_id, [asset_id])


@router.delete("/{collection_id}/assets/{asset_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_collection_asset(
    collection_id: UUID, asset_id: UUID, access: Member, services: ServicesDep, db: Db
) -> None:
    """Take an asset out of a collection; editors and admins only."""
    await services.collections.remove_assets(db, access, collection_id, [asset_id])
