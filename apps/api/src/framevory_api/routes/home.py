from fastapi import APIRouter

from framevory.events.models import EventStatus
from framevory.orgs.models import Role
from framevory_api.deps import Db, Member, ServicesDep
from framevory_api.library_schemas import HomeOut
from framevory_api.routes.assets import asset_outs
from framevory_api.routes.collections import collection_outs
from framevory_api.routes.events import event_outs

router = APIRouter(prefix="/orgs/{org_id}/home", tags=["home"])

RECENT_ASSETS = 12
HOME_ITEMS = 6


@router.get("")
async def get_home(access: Member, services: ServicesDep, db: Db) -> HomeOut:
    """Return recent assets, favorites, collections, events and open suggestions."""
    recent = await services.assets.list_assets(db, access, limit=RECENT_ASSETS)
    favorites = await services.favorites.list_assets(db, access, limit=HOME_ITEMS)
    collections = sorted(
        await services.collections.list_collections(db, access),
        key=lambda item: item.collection.updated_at,
        reverse=True,
    )[:HOME_ITEMS]
    events = (await services.events.list_events(db, access, EventStatus.CONFIRMED))[:HOME_ITEMS]
    suggestions = (
        0 if access.role == Role.VIEWER else await services.events.suggestion_count(db, access)
    )
    return HomeOut(
        recent=await asset_outs(db, access.tenant_id, recent),
        favorites=await asset_outs(db, access.tenant_id, favorites),
        collections=await collection_outs(db, access, collections),
        events=await event_outs(db, access, events),
        suggestion_count=suggestions,
    )
