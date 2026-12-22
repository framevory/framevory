import asyncio
from uuid import UUID

from fastapi import APIRouter, Response, status

from framevory.auth.models import AuthMethod, User
from framevory.auth.passwords import Passwords
from framevory.auth.users import create_user, find_user_by_email, get_user
from framevory.common.errors import ConflictError, InvalidInputError
from framevory.orgs.models import Invitation, Role
from framevory_api.cookies import set_session_cookies
from framevory_api.deps import Db, MaybePrincipal, Member, ServicesDep
from framevory_api.schemas import (
    CurrentUser,
    InvitationAccept,
    InvitationAccepted,
    InvitationCreate,
    InvitationCreated,
    InvitationOut,
    InvitationPreviewOut,
    InvitationToken,
)

router = APIRouter(tags=["invitations"])


def _invitation_out(invitation: Invitation) -> InvitationOut:
    """Describe a pending invitation without its token."""
    return InvitationOut(
        id=invitation.id,
        email=invitation.email,
        role=Role(invitation.role),
        expires_at=invitation.expires_at,
        created_at=invitation.created_at,
    )


@router.get("/orgs/{org_id}/invitations")
async def list_invitations(access: Member, services: ServicesDep, db: Db) -> list[InvitationOut]:
    """List invitations that can still be accepted."""
    return [_invitation_out(item) for item in await services.invitations.list_pending(db, access)]


@router.post("/orgs/{org_id}/invitations", status_code=status.HTTP_201_CREATED)
async def create_invitation(
    body: InvitationCreate, access: Member, services: ServicesDep, db: Db
) -> InvitationCreated:
    """Invite someone; the link is returned once for the admin to share."""
    issued = await services.invitations.invite(db, access, body.email, body.role)
    return InvitationCreated(
        invitation=_invitation_out(issued.invitation),
        accept_url=services.public_link(f"/invite#token={issued.token}"),
    )


@router.delete("/orgs/{org_id}/invitations/{invitation_id}", status_code=204)
async def revoke_invitation(
    invitation_id: UUID, access: Member, services: ServicesDep, db: Db
) -> None:
    """Revoke a pending invitation."""
    await services.invitations.revoke(db, access, invitation_id)


@router.post("/invitations/preview")
async def preview_invitation(
    body: InvitationToken, services: ServicesDep, db: Db
) -> InvitationPreviewOut:
    """Show what an invitation offers before accepting it."""
    preview = await services.invitations.preview(db, body.token)
    return InvitationPreviewOut(
        organization_name=preview.organization_name,
        email=preview.email,
        role=Role(preview.role),
        expires_at=preview.expires_at,
    )


@router.post("/invitations/accept")
async def accept_invitation(
    body: InvitationAccept,
    principal: MaybePrincipal,
    response: Response,
    services: ServicesDep,
    db: Db,
) -> InvitationAccepted:
    """Join an organization; people without an account create one with the invited address."""
    invitation = await services.invitations.open(db, body.token)
    csrf_token = None
    if principal is not None:
        user: User | None = await get_user(db, principal.user_id)
    else:
        user = await _create_invited_user(services.passwords, db, invitation, body)
        issued = await services.sessions.issue(db, user.id, AuthMethod.PASSWORD)
        set_session_cookies(response, issued, secure=services.secure_cookies)
        csrf_token = issued.csrf_token
    if user is None:
        raise InvalidInputError("Sign in to accept this invitation")
    membership = await services.invitations.accept(db, invitation, user)
    return InvitationAccepted(
        organization_id=membership.tenant_id,
        role=Role(membership.role),
        user=CurrentUser.model_validate(user, from_attributes=True),
        csrf_token=csrf_token,
    )


async def _create_invited_user(
    passwords: Passwords, db: Db, invitation: Invitation, body: InvitationAccept
) -> User:
    """Create the account for an invited address that has none yet."""
    if await find_user_by_email(db, invitation.email) is not None:
        raise ConflictError("Sign in to accept this invitation", code="account_exists")
    if not body.display_name or not body.password:
        raise InvalidInputError(
            "Choose a display name and password to create your account", code="account_required"
        )
    password_hash = await asyncio.to_thread(passwords.hash, body.password)
    return await create_user(
        db,
        email=invitation.email,
        display_name=body.display_name,
        password_hash=password_hash,
    )
