from uuid import UUID

from fastapi import APIRouter, status

from framevory.auth.models import User
from framevory.common.errors import PermissionDeniedError
from framevory.config.schema import Registration
from framevory.orgs.models import Membership, Organization, Role
from framevory_api.deps import CurrentPrincipal, Db, Member, ServicesDep
from framevory_api.schemas import (
    MemberOut,
    OrganizationCreate,
    OrganizationOut,
    OrganizationUpdate,
    RoleUpdate,
)

router = APIRouter(prefix="/orgs", tags=["organizations"])


def _organization_out(organization: Organization, role: str) -> OrganizationOut:
    """Describe an organization with the caller's role."""
    return OrganizationOut(
        id=organization.id,
        name=organization.name,
        slug=organization.slug,
        role=Role(role),
        created_at=organization.created_at,
        suspended=organization.suspended_at is not None,
    )


def _member_out(membership: Membership, user: User) -> MemberOut:
    """Describe a member."""
    return MemberOut(
        user_id=user.id,
        email=user.email,
        display_name=user.display_name,
        role=Role(membership.role),
        joined_at=membership.created_at,
    )


@router.get("")
async def list_organizations(
    principal: CurrentPrincipal, services: ServicesDep, db: Db
) -> list[OrganizationOut]:
    """List the organizations the caller belongs to."""
    rows = await services.organizations.list_for_user(db, principal.user_id)
    return [_organization_out(organization, role) for organization, role in rows]


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_organization(
    body: OrganizationCreate, principal: CurrentPrincipal, services: ServicesDep, db: Db
) -> OrganizationOut:
    """Create an organization; instance admins always, other users when registration is open."""
    open_registration = services.config.instance.registration == Registration.OPEN
    if not (principal.is_instance_admin or open_registration):
        raise PermissionDeniedError("Only instance admins can create organizations")
    organization = await services.organizations.create(
        db, name=body.name, slug=body.slug, creator_id=principal.user_id
    )
    return _organization_out(organization, Role.ADMIN)


@router.get("/{org_id}")
async def read_organization(access: Member, services: ServicesDep, db: Db) -> OrganizationOut:
    """Return one organization."""
    return _organization_out(await services.organizations.get(db, access), access.role)


@router.patch("/{org_id}")
async def update_organization(
    body: OrganizationUpdate, access: Member, services: ServicesDep, db: Db
) -> OrganizationOut:
    """Rename an organization."""
    organization = await services.organizations.rename(db, access, body.name)
    return _organization_out(organization, access.role)


@router.get("/{org_id}/members")
async def list_members(access: Member, services: ServicesDep, db: Db) -> list[MemberOut]:
    """List the members of an organization."""
    rows = await services.organizations.list_members(db, access)
    return [_member_out(membership, user) for membership, user in rows]


@router.patch("/{org_id}/members/{user_id}")
async def change_member_role(
    user_id: UUID, body: RoleUpdate, access: Member, services: ServicesDep, db: Db
) -> MemberOut:
    """Change a member's role."""
    membership = await services.organizations.change_role(db, access, user_id, body.role)
    return _member_out(membership, await db.get_one(User, user_id))


@router.delete("/{org_id}/members/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_member(user_id: UUID, access: Member, services: ServicesDep, db: Db) -> None:
    """Remove a member or leave the organization."""
    await services.organizations.remove_member(db, access, user_id)
