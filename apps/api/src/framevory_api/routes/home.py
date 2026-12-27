from fastapi import APIRouter

from framevory.assets.filters import AssetSelection
from framevory.assets.models import AssetStatus
from framevory.events.models import EventStatus
from framevory.orgs.models import Role
from framevory.sources.models import SourceKind, SourceStatus
from framevory_api.deps import Db, Member, ServicesDep
from framevory_api.library_schemas import HomeOut, SourceProblemOut
from framevory_api.routes.assets import asset_outs
from framevory_api.routes.collections import collection_outs
from framevory_api.routes.events import event_outs

router = APIRouter(prefix="/orgs/{org_id}/home", tags=["home"])

RECENT_ASSETS = 12
HOME_ITEMS = 6


@router.get("")
async def get_home(access: Member, services: ServicesDep, db: Db) -> HomeOut:
    """Return recent work, and what editors and admins can review or repair."""
    recent = await services.assets.list_assets(db, access, limit=RECENT_ASSETS)
    favorites = await services.favorites.list_assets(db, access, limit=HOME_ITEMS)
    collections = sorted(
        await services.collections.list_collections(db, access),
        key=lambda item: item.collection.updated_at,
        reverse=True,
    )[:HOME_ITEMS]
    events = (await services.events.list_events(db, access, EventStatus.CONFIRMED))[:HOME_ITEMS]
    suggestions = failed = 0
    if access.role != Role.VIEWER:
        suggestions = await services.events.suggestion_count(db, access)
        failed = await services.assets.count(db, access, AssetSelection(status=AssetStatus.FAILED))
    problems = (
        await services.sources.list_sources(db, access, SourceStatus.ERROR)
        if access.role == Role.ADMIN
        else []
    )
    return HomeOut(
        recent=await asset_outs(db, access, recent),
        favorites=await asset_outs(db, access, favorites),
        collections=await collection_outs(db, access, collections),
        events=await event_outs(db, access, events),
        suggestion_count=suggestions,
        failed_count=failed,
        source_problems=[
            SourceProblemOut(
                id=source.id,
                kind=SourceKind(source.kind),
                name=source.name,
                error_code=source.last_error_code,
            )
            for source in problems
        ],
    )
