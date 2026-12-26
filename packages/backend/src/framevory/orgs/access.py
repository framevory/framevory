from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from framevory.common.errors import NotFoundError, PermissionDeniedError
from framevory.db.context import set_request_context
from framevory.orgs.models import Membership, Organization, Role

ROLE_RANK = {Role.VIEWER: 0, Role.EDITOR: 1, Role.ADMIN: 2}


class OrganizationSuspendedError(PermissionDeniedError):
    """The organization is suspended: members may read, download and export only."""

    code = "organization_suspended"


@dataclass(frozen=True)
class OrgAccess:
    """A verified membership of the user in the organization a request targets."""

    tenant_id: UUID
    user_id: UUID
    role: Role
    suspended: bool = False

    def require(self, minimum: Role) -> None:
        """Refuse the action unless the member has at least the given role."""
        if ROLE_RANK[self.role] < ROLE_RANK[minimum]:
            raise PermissionDeniedError(f"This action requires the {minimum} role")

    def require_active(self) -> None:
        """Refuse work that adds content or cost while the organization is suspended."""
        if self.suspended:
            raise OrganizationSuspendedError("The organization is suspended")


async def resolve_access(db: AsyncSession, user_id: UUID, tenant_id: UUID) -> OrgAccess:
    """Check membership and bind the tenant to the transaction; non-members get not found."""
    row = (
        await db.execute(
            select(Membership.role, Organization.suspended_at)
            .join(Organization, Organization.id == Membership.tenant_id)
            .where(
                Membership.tenant_id == tenant_id,
                Membership.user_id == user_id,
                Organization.deleted_at.is_(None),
            )
        )
    ).one_or_none()
    if row is None:
        raise NotFoundError("Organization not found")
    await set_request_context(db, user_id=user_id, tenant_id=tenant_id)
    role, suspended_at = row
    return OrgAccess(tenant_id, user_id, Role(role), suspended_at is not None)


@asynccontextmanager
async def member_transaction(
    session_factory: async_sessionmaker[AsyncSession], user_id: UUID, tenant_id: UUID
) -> AsyncIterator[tuple[AsyncSession, OrgAccess]]:
    """Open a short transaction for a member, for work that waits for a provider in between."""
    async with session_factory() as db, db.begin():
        await set_request_context(db, user_id=user_id)
        yield db, await resolve_access(db, user_id, tenant_id)


async def is_suspended(db: AsyncSession, tenant_id: UUID) -> bool:
    """Tell whether an organization visible in the current context is suspended."""
    suspended_at = await db.scalar(
        select(Organization.suspended_at).where(Organization.id == tenant_id)
    )
    return suspended_at is not None
