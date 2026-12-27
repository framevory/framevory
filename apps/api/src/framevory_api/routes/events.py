from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query, status

from framevory.events.models import EventOrigin, EventStatus
from framevory.events.service import EventSummary
from framevory.media.service import MediaService
from framevory.orgs.access import OrgAccess
from framevory.orgs.models import Role
from framevory_api.deps import Db, Member, ServicesDep
from framevory_api.library_schemas import EventConfirmBody, EventOut, EventPatch, EventWrite
from framevory_api.routes.assets import asset_page, thumbnail_url
from framevory_api.storage_schemas import AssetIdsBody, AssetPage

router = APIRouter(prefix="/orgs/{org_id}/events", tags=["events"])


async def event_outs(db: Db, access: OrgAccess, summaries: list[EventSummary]) -> list[EventOut]:
    """Describe events with their cover thumbnails."""
    covers = [item.cover for item in summaries if item.cover is not None]
    versions = await MediaService.current_derivatives(db, access.tenant_id, covers)
    return [
        EventOut(
            id=item.event.id,
            name=item.event.name,
            description=item.event.description,
            status=EventStatus(item.event.status),
            origin=EventOrigin(item.event.origin),
            starts_at=item.event.starts_at,
            ends_at=item.event.ends_at,
            asset_count=item.asset_count,
            cover_url=thumbnail_url(item.cover, versions),
            can_delete=access.role == Role.ADMIN
            or (access.role == Role.EDITOR and item.event.created_by == access.user_id),
            created_at=item.event.created_at,
        )
        for item in summaries
    ]


async def _one(db: Db, access: OrgAccess, services: ServicesDep, event_id: UUID) -> EventOut:
    """Describe one event."""
    return (await event_outs(db, access, [await services.events.summary(db, access, event_id)]))[0]


@router.get("")
async def list_events(
    access: Member,
    services: ServicesDep,
    db: Db,
    status_filter: Annotated[EventStatus, Query(alias="status")] = EventStatus.CONFIRMED,
) -> list[EventOut]:
    """List events; suggestions and dismissed events are for editors and admins."""
    return await event_outs(
        db, access, await services.events.list_events(db, access, status_filter)
    )


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_event(body: EventWrite, access: Member, services: ServicesDep, db: Db) -> EventOut:
    """Create an event by hand; editors and admins only."""
    event = await services.events.create(db, access, body.name, body.description)
    return await _one(db, access, services, event.id)


@router.post("/suggest", status_code=status.HTTP_202_ACCEPTED)
async def suggest_events(access: Member, services: ServicesDep, db: Db) -> None:
    """Group ungrouped assets into new suggestions in the background; editors and admins."""
    await services.events.request_suggestions(db, access)


@router.get("/{event_id}")
async def get_event(event_id: UUID, access: Member, services: ServicesDep, db: Db) -> EventOut:
    """Return one event."""
    return await _one(db, access, services, event_id)


@router.patch("/{event_id}")
async def update_event(
    event_id: UUID, body: EventPatch, access: Member, services: ServicesDep, db: Db
) -> EventOut:
    """Rename or describe an event; editors and admins only."""
    await services.events.update(db, access, event_id, name=body.name, description=body.description)
    return await _one(db, access, services, event_id)


@router.post("/{event_id}/confirm")
async def confirm_event(
    event_id: UUID, body: EventConfirmBody, access: Member, services: ServicesDep, db: Db
) -> EventOut:
    """Accept a suggestion as an event; editors and admins only."""
    await services.events.confirm(db, access, event_id, body.name)
    return await _one(db, access, services, event_id)


@router.post("/{event_id}/dismiss")
async def dismiss_event(event_id: UUID, access: Member, services: ServicesDep, db: Db) -> EventOut:
    """Reject a suggestion; editors and admins only."""
    await services.events.dismiss(db, access, event_id)
    return await _one(db, access, services, event_id)


@router.delete("/{event_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_event(event_id: UUID, access: Member, services: ServicesDep, db: Db) -> None:
    """Delete an event; its creator and admins only."""
    await services.events.delete(db, access, event_id)


@router.get("/{event_id}/assets")
async def list_event_assets(
    event_id: UUID,
    access: Member,
    services: ServicesDep,
    db: Db,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    cursor: UUID | None = None,
) -> AssetPage:
    """List the visible assets of an event, newest first."""
    assets = await services.events.list_assets(db, access, event_id, limit=limit + 1, before=cursor)
    return await asset_page(db, access, assets, limit)


@router.post("/{event_id}/assets/remove", status_code=status.HTTP_204_NO_CONTENT)
async def remove_event_assets(
    event_id: UUID, body: AssetIdsBody, access: Member, services: ServicesDep, db: Db
) -> None:
    """Take many assets out of a confirmed event; editors and admins only."""
    await services.events.remove_assets(db, access, event_id, body.asset_ids)


@router.put("/{event_id}/assets/{asset_id}", status_code=status.HTTP_204_NO_CONTENT)
async def add_event_asset(
    event_id: UUID, asset_id: UUID, access: Member, services: ServicesDep, db: Db
) -> None:
    """Put an asset in a confirmed event; editors and admins only."""
    await services.events.add_asset(db, access, event_id, asset_id)


@router.delete("/{event_id}/assets/{asset_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_event_asset(
    event_id: UUID, asset_id: UUID, access: Member, services: ServicesDep, db: Db
) -> None:
    """Take an asset out of a confirmed event; editors and admins only."""
    await services.events.remove_assets(db, access, event_id, [asset_id])
