from fastapi import APIRouter, Response

from framevory.auth.models import AuthMethod
from framevory.system.setup import SetupRequest
from framevory_api.cookies import set_session_cookies
from framevory_api.deps import Db, ServicesDep
from framevory_api.schemas import CurrentUser, SessionStarted, SetupComplete, SetupStatus

router = APIRouter(prefix="/setup", tags=["setup"])


@router.get("/status")
async def setup_status(services: ServicesDep, db: Db) -> SetupStatus:
    """Report whether the first instance admin still has to be created."""
    return SetupStatus(setup_required=await services.setup.is_required(db))


@router.post("/complete")
async def complete_setup(
    body: SetupComplete, response: Response, services: ServicesDep, db: Db
) -> SessionStarted:
    """Create the first instance admin and organization with a one-time setup token."""
    result = await services.setup.complete(
        db,
        SetupRequest(
            token=body.token,
            email=body.email,
            display_name=body.display_name,
            password=body.password,
            organization_name=body.organization_name,
            organization_slug=body.organization_slug,
        ),
    )
    issued = await services.sessions.issue(db, result.admin.id, AuthMethod.PASSWORD)
    set_session_cookies(response, issued, secure=services.secure_cookies)
    return SessionStarted(
        user=CurrentUser.model_validate(result.admin, from_attributes=True),
        csrf_token=issued.csrf_token,
        expires_at=issued.expires_at,
    )
