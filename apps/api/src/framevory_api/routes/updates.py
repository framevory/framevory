from fastapi import APIRouter, status
from sqlalchemy.ext.asyncio import AsyncSession

from framevory.auth.models import User
from framevory.auth.sessions import Principal
from framevory.updates.models import UpdateState, UpdateStep, UpdateTrigger
from framevory.updates.service import RunView
from framevory.updates.settings import UpdateSettings
from framevory_api.deps import Db, InstanceAdmin, ServicesDep
from framevory_api.services import Services
from framevory_api.update_schemas import (
    NewVersionOut,
    UpdateRunOut,
    UpdateSettingsIn,
    UpdatesOut,
    UpdateStartIn,
)

router = APIRouter(prefix="/admin/updates", tags=["updates"])


def _run_out(view: RunView) -> UpdateRunOut:
    """Describe one update."""
    run = view.run
    return UpdateRunOut(
        id=run.id,
        trigger=UpdateTrigger(run.trigger),
        from_version=run.from_version,
        to_version=run.to_version,
        state=UpdateState(run.state),
        step=UpdateStep(run.step),
        started_by=view.started_by,
        created_at=run.created_at,
        finished_at=run.finished_at,
    )


async def _updates(services: Services, db: AsyncSession, admin: Principal) -> UpdatesOut:
    """Describe the update page for one admin."""
    view = await services.updates.view(db)
    user = await db.get_one(User, admin.user_id)
    release = view.available
    return UpdatesOut(
        current_version=view.current,
        button=view.button,
        check_locked=view.locked,
        check=view.settings.check,
        automatic=view.settings.automatic,
        hour=view.settings.hour,
        time_zone=view.settings.time_zone,
        checked_at=view.checked_at,
        check_failed=view.check_failed,
        needs_password=user.password_hash is not None,
        available=NewVersionOut(
            version=release.version or "",
            highlights=release.highlights,
            page_url=release.page_url,
            published_at=release.published_at,
        )
        if release
        else None,
        active=_run_out(view.active) if view.active else None,
        failure=_run_out(view.failure) if view.failure else None,
        history=[_run_out(item) for item in view.history],
    )


@router.get("")
async def read_updates(admin: InstanceAdmin, services: ServicesDep, db: Db) -> UpdatesOut:
    """Show the newest version, the update settings and the last updates."""
    return await _updates(services, db, admin)


@router.put("/settings")
async def set_update_settings(
    body: UpdateSettingsIn, admin: InstanceAdmin, services: ServicesDep, db: Db
) -> UpdatesOut:
    """Turn the check and the automatic updates on or off."""
    settings = UpdateSettings(body.check, body.automatic, body.hour, body.time_zone)
    await services.updates.set(db, admin.user_id, settings)
    return await _updates(services, db, admin)


@router.post("/start", status_code=status.HTTP_202_ACCEPTED)
async def start_update(
    body: UpdateStartIn, admin: InstanceAdmin, services: ServicesDep, db: Db
) -> UpdatesOut:
    """Start the update to the version that the admin confirmed with a password."""
    await services.auth.confirm(db, admin, body.password)
    await services.updates.start(db, admin.user_id, body.version)
    return await _updates(services, db, admin)
