from fastapi import APIRouter, Request, Response, status

from framevory.auth.sessions import IssuedSession
from framevory.auth.users import get_user
from framevory.common.errors import AuthenticationError
from framevory_api.cookies import clear_session_cookies, set_session_cookies
from framevory_api.deps import CurrentPrincipal, Db, ServicesDep, client_ip
from framevory_api.schemas import (
    CurrentUser,
    LoginRequest,
    PasswordResetCompleteRequest,
    SessionStarted,
)
from framevory_api.services import Services

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/login")
async def login(
    body: LoginRequest, request: Request, response: Response, services: ServicesDep, db: Db
) -> SessionStarted:
    """Sign in with email and password."""
    issued = await services.auth.login(db, body.email, body.password, client_ip(request))
    return await _started(services, db, response, issued)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
async def logout(
    principal: CurrentPrincipal, response: Response, services: ServicesDep, db: Db
) -> None:
    """End the current session."""
    await services.auth.logout(db, principal)
    clear_session_cookies(response, secure=services.secure_cookies)


@router.post("/refresh")
async def refresh(
    principal: CurrentPrincipal, response: Response, services: ServicesDep, db: Db
) -> SessionStarted:
    """Replace the session token, keeping the absolute expiry."""
    issued = await services.sessions.rotate(db, principal)
    return await _started(services, db, response, issued)


@router.post("/password-reset/complete", status_code=status.HTTP_204_NO_CONTENT)
async def complete_password_reset(
    body: PasswordResetCompleteRequest, services: ServicesDep, db: Db
) -> None:
    """Set a new password with a reset token issued by an administrator."""
    await services.auth.complete_reset(db, body.token, body.new_password)


async def _started(
    services: Services, db: Db, response: Response, issued: IssuedSession
) -> SessionStarted:
    """Set the session cookies and describe the new session."""
    user = await get_user(db, issued.user_id)
    if user is None:
        raise AuthenticationError("Sign in to continue")
    set_session_cookies(response, issued, secure=services.secure_cookies)
    return SessionStarted(
        user=CurrentUser.model_validate(user, from_attributes=True),
        csrf_token=issued.csrf_token,
        expires_at=issued.expires_at,
    )
