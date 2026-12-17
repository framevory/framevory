from uuid import UUID

from fastapi import APIRouter, status

from framevory.common.errors import NotFoundError
from framevory_api.deps import CurrentPrincipal, Db, ServicesDep
from framevory_api.schemas import CurrentUser, IdentityOut, PasswordChangeRequest, SessionInfo

router = APIRouter(prefix="/me", tags=["me"])


@router.get("")
async def read_me(principal: CurrentPrincipal) -> CurrentUser:
    """Return the signed-in user."""
    return CurrentUser(
        id=principal.user_id,
        email=principal.email,
        display_name=principal.display_name,
        is_instance_admin=principal.is_instance_admin,
    )


@router.post("/password", status_code=status.HTTP_204_NO_CONTENT)
async def change_password(
    body: PasswordChangeRequest, principal: CurrentPrincipal, services: ServicesDep, db: Db
) -> None:
    """Change the password and sign out every other session."""
    await services.auth.change_password(db, principal, body.current_password, body.new_password)


@router.get("/sessions")
async def list_sessions(
    principal: CurrentPrincipal, services: ServicesDep, db: Db
) -> list[SessionInfo]:
    """List the active sessions of the signed-in user."""
    records = await services.sessions.list_active(db, principal.user_id)
    return [
        SessionInfo(
            id=record.id,
            auth_method=record.auth_method,
            created_at=record.created_at,
            last_seen_at=record.last_seen_at,
            expires_at=record.expires_at,
            current=record.id == principal.session_id,
        )
        for record in records
    ]


@router.delete("/sessions/{session_id}", status_code=status.HTTP_204_NO_CONTENT)
async def revoke_session(
    session_id: UUID, principal: CurrentPrincipal, services: ServicesDep, db: Db
) -> None:
    """Sign out one of the user's sessions."""
    if not await services.sessions.revoke(db, principal.user_id, session_id):
        raise NotFoundError("Session not found")


@router.get("/identities")
async def list_identities(
    principal: CurrentPrincipal, services: ServicesDep, db: Db
) -> list[IdentityOut]:
    """List the external accounts linked to the signed-in user."""
    identities = await services.oidc.identities(db, principal.user_id)
    return [IdentityOut.model_validate(item, from_attributes=True) for item in identities]


@router.delete("/identities/{identity_id}", status_code=status.HTTP_204_NO_CONTENT)
async def unlink_identity(
    identity_id: UUID, principal: CurrentPrincipal, services: ServicesDep, db: Db
) -> None:
    """Remove a linked external account."""
    await services.oidc.unlink(db, principal.user_id, identity_id)
