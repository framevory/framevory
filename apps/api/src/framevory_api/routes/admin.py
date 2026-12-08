from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query, status

from framevory.auth.admin import UserChanges
from framevory_api.deps import Db, InstanceAdmin, ServicesDep
from framevory_api.schemas import (
    AdminOrganizationOut,
    AdminUserCreate,
    AdminUserCreated,
    AdminUserOut,
    AdminUserPage,
    AdminUserUpdate,
    AuditEventOut,
    AuditPage,
    PasswordLink,
)

router = APIRouter(prefix="/admin", tags=["admin"])

Limit = Annotated[int, Query(ge=1, le=200)]


@router.get("/users")
async def list_users(
    admin: InstanceAdmin,
    services: ServicesDep,
    db: Db,
    limit: Limit = 50,
    cursor: UUID | None = None,
) -> AdminUserPage:
    """List accounts in creation order."""
    users = await services.user_admin.list_users(db, limit=limit + 1, after=cursor)
    page = users[:limit]
    return AdminUserPage(
        items=[AdminUserOut.model_validate(user, from_attributes=True) for user in page],
        next_cursor=page[-1].id if len(users) > limit else None,
    )


@router.post("/users", status_code=status.HTTP_201_CREATED)
async def create_user(
    body: AdminUserCreate, admin: InstanceAdmin, services: ServicesDep, db: Db
) -> AdminUserCreated:
    """Create an account and return a one-time link to choose its password."""
    user, issued = await services.user_admin.create(
        db, admin.user_id, body.email, body.display_name
    )
    return AdminUserCreated(
        user=AdminUserOut.model_validate(user, from_attributes=True),
        password_url=services.public_link(f"/reset-password#token={issued.token}"),
    )


@router.patch("/users/{user_id}")
async def update_user(
    user_id: UUID, body: AdminUserUpdate, admin: InstanceAdmin, services: ServicesDep, db: Db
) -> AdminUserOut:
    """Enable, disable, promote or demote an account."""
    user = await services.user_admin.update(
        db,
        admin.user_id,
        user_id,
        UserChanges(status=body.status, is_instance_admin=body.is_instance_admin),
    )
    return AdminUserOut.model_validate(user, from_attributes=True)


@router.post("/users/{user_id}/password-reset")
async def reset_user_password(
    user_id: UUID, admin: InstanceAdmin, services: ServicesDep, db: Db
) -> PasswordLink:
    """Return a one-time password reset link for an account."""
    issued = await services.user_admin.issue_reset(db, admin.user_id, user_id)
    return PasswordLink(
        password_url=services.public_link(f"/reset-password#token={issued.token}"),
        expires_at=issued.expires_at,
    )


@router.delete("/users/{user_id}/sessions", status_code=status.HTTP_204_NO_CONTENT)
async def revoke_user_sessions(
    user_id: UUID, admin: InstanceAdmin, services: ServicesDep, db: Db
) -> None:
    """Sign an account out on every device."""
    await services.user_admin.revoke_sessions(db, admin.user_id, user_id)


@router.get("/organizations")
async def list_organizations(
    admin: InstanceAdmin, services: ServicesDep, db: Db
) -> list[AdminOrganizationOut]:
    """List every organization without granting access to its content."""
    organizations = await services.user_admin.list_organizations(db)
    return [
        AdminOrganizationOut.model_validate(item, from_attributes=True) for item in organizations
    ]


@router.get("/audit")
async def list_instance_audit(
    admin: InstanceAdmin,
    services: ServicesDep,
    db: Db,
    limit: Limit = 50,
    cursor: UUID | None = None,
) -> AuditPage:
    """List instance-level audit events, newest first."""
    events = await services.audit.list_for_tenant(db, None, limit=limit + 1, before=cursor)
    page = events[:limit]
    return AuditPage(
        items=[AuditEventOut.model_validate(event, from_attributes=True) for event in page],
        next_cursor=page[-1].id if len(events) > limit else None,
    )
