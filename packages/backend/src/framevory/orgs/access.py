from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from framevory.common.errors import NotFoundError, PermissionDeniedError
from framevory.db.context import set_request_context
from framevory.orgs.models import Membership, Role

ROLE_RANK = {Role.VIEWER: 0, Role.EDITOR: 1, Role.ADMIN: 2}


@dataclass(frozen=True)
class OrgAccess:
    """A verified membership of the user in the organization a request targets."""

    tenant_id: UUID
    user_id: UUID
    role: Role

    def require(self, minimum: Role) -> None:
        """Refuse the action unless the member has at least the given role."""
        if ROLE_RANK[self.role] < ROLE_RANK[minimum]:
            raise PermissionDeniedError(f"This action requires the {minimum} role")


async def resolve_access(db: AsyncSession, user_id: UUID, tenant_id: UUID) -> OrgAccess:
    """Check membership and bind the tenant to the transaction; non-members get not found."""
    role = await db.scalar(
        select(Membership.role).where(
            Membership.tenant_id == tenant_id, Membership.user_id == user_id
        )
    )
    if role is None:
        raise NotFoundError("Organization not found")
    await set_request_context(db, user_id=user_id, tenant_id=tenant_id)
    return OrgAccess(tenant_id, user_id, Role(role))
