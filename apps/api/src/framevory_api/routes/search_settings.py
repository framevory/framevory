from fastapi import APIRouter, status
from sqlalchemy.ext.asyncio import AsyncSession

from framevory_api.deps import Db, InstanceAdmin, ServicesDep
from framevory_api.search_schemas import SearchSettingsIn, SearchSettingsOut
from framevory_api.services import Services

router = APIRouter(prefix="/admin/search", tags=["search"])


async def _settings(services: Services, db: AsyncSession) -> SearchSettingsOut:
    """Describe the search settings of the instance."""
    view = await services.search_settings.view(db)
    return SearchSettingsOut(
        editable=view.editable,
        origin=view.settings.origin,
        method=view.settings.method,
        compared_files=view.settings.compared_files,
        embeddings_ready=view.embeddings_ready,
        ai_ready=view.ai_ready,
        largest_library=view.largest_library,
    )


@router.get("")
async def search_settings(admin: InstanceAdmin, services: ServicesDep, db: Db) -> SearchSettingsOut:
    """Show the search method, the models that it can use and the size of the largest library."""
    return await _settings(services, db)


@router.put("")
async def set_search_settings(
    body: SearchSettingsIn, admin: InstanceAdmin, services: ServicesDep, db: Db
) -> SearchSettingsOut:
    """Select the search method and how many files the AI model compares."""
    await services.search_settings.set(db, admin.user_id, body.method, body.compared_files)
    return await _settings(services, db)


@router.delete("", status_code=status.HTTP_204_NO_CONTENT)
async def delete_search_settings(admin: InstanceAdmin, services: ServicesDep, db: Db) -> None:
    """Return to the search settings of the configuration file."""
    await services.search_settings.delete(db, admin.user_id)
