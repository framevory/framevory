from collections.abc import Sequence
from uuid import UUID

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from framevory.audit.models import AuditResult
from framevory.audit.service import AuditEntry, AuditLog
from framevory.auth.models import User
from framevory.common.errors import ConflictError, NotFoundError
from framevory.orgs.access import OrgAccess
from framevory.orgs.models import Group, GroupMembership, Membership, Role
from framevory.sources.models import GroupPrincipal

MAX_GROUP_PRINCIPALS = 100


class GroupService:
    """Named sets of members used to grant access."""

    def __init__(self, audit: AuditLog) -> None:
        self._audit = audit

    async def list_groups(self, db: AsyncSession, access: OrgAccess) -> Sequence[tuple[Group, int]]:
        """Return the organization's groups with their member counts."""
        rows = await db.execute(
            select(Group, func.count(GroupMembership.user_id))
            .outerjoin(GroupMembership, GroupMembership.group_id == Group.id)
            .where(Group.tenant_id == access.tenant_id)
            .group_by(Group.id)
            .order_by(Group.name)
        )
        return [(group, count) for group, count in rows]

    async def create(self, db: AsyncSession, access: OrgAccess, name: str) -> Group:
        """Create a group with a unique name; admins only."""
        access.require(Role.ADMIN)
        await self._ensure_name_free(db, access, name)
        group = Group(tenant_id=access.tenant_id, name=name.strip())
        db.add(group)
        await db.flush()
        await self._record(db, access, "group.create", group.id)
        return group

    async def rename(self, db: AsyncSession, access: OrgAccess, group_id: UUID, name: str) -> Group:
        """Rename a group; admins only."""
        access.require(Role.ADMIN)
        group = await self.get(db, access, group_id)
        if group.name != name.strip():
            await self._ensure_name_free(db, access, name)
            group.name = name.strip()
        await self._record(db, access, "group.update", group.id)
        return group

    async def delete(self, db: AsyncSession, access: OrgAccess, group_id: UUID) -> None:
        """Delete a group and its memberships; admins only."""
        access.require(Role.ADMIN)
        group = await self.get(db, access, group_id)
        await db.delete(group)
        await self._record(db, access, "group.delete", group_id)

    async def get(self, db: AsyncSession, access: OrgAccess, group_id: UUID) -> Group:
        """Return a group of the organization or raise not found."""
        group = await db.scalar(
            select(Group).where(Group.id == group_id, Group.tenant_id == access.tenant_id)
        )
        if group is None:
            raise NotFoundError("Group not found")
        return group

    async def members(self, db: AsyncSession, access: OrgAccess, group_id: UUID) -> Sequence[User]:
        """Return the users in a group."""
        await self.get(db, access, group_id)
        return (
            await db.scalars(
                select(User)
                .join(GroupMembership, GroupMembership.user_id == User.id)
                .where(
                    GroupMembership.tenant_id == access.tenant_id,
                    GroupMembership.group_id == group_id,
                )
                .order_by(User.display_name, User.email)
            )
        ).all()

    async def add_member(
        self, db: AsyncSession, access: OrgAccess, group_id: UUID, user_id: UUID
    ) -> None:
        """Put an organization member in a group; admins only."""
        access.require(Role.ADMIN)
        await self.get(db, access, group_id)
        if await db.get(Membership, (access.tenant_id, user_id)) is None:
            raise NotFoundError("Member not found")
        if await db.get(GroupMembership, (group_id, user_id)) is None:
            db.add(GroupMembership(tenant_id=access.tenant_id, group_id=group_id, user_id=user_id))
            await self._record(db, access, "group.member_add", group_id, {"user_id": str(user_id)})

    async def remove_member(
        self, db: AsyncSession, access: OrgAccess, group_id: UUID, user_id: UUID
    ) -> None:
        """Take a member out of a group; admins only."""
        access.require(Role.ADMIN)
        await self.get(db, access, group_id)
        membership = await db.get(GroupMembership, (group_id, user_id))
        if membership is None:
            raise NotFoundError("Member not found in group")
        await db.delete(membership)
        await self._record(db, access, "group.member_remove", group_id, {"user_id": str(user_id)})

    async def principals(self, db: AsyncSession, access: OrgAccess, group_id: UUID) -> list[str]:
        """Return the upstream principals mapped to a group; admins only."""
        access.require(Role.ADMIN)
        await self.get(db, access, group_id)
        return list(
            (
                await db.scalars(
                    select(GroupPrincipal.principal)
                    .where(
                        GroupPrincipal.tenant_id == access.tenant_id,
                        GroupPrincipal.group_id == group_id,
                    )
                    .order_by(GroupPrincipal.principal)
                )
            ).all()
        )

    async def set_principals(
        self, db: AsyncSession, access: OrgAccess, group_id: UUID, principals: Sequence[str]
    ) -> list[str]:
        """Replace the upstream principals whose file access the group's members get."""
        access.require(Role.ADMIN)
        await self.get(db, access, group_id)
        wanted = sorted(set(principals))
        await db.execute(
            delete(GroupPrincipal).where(
                GroupPrincipal.tenant_id == access.tenant_id, GroupPrincipal.group_id == group_id
            )
        )
        db.add_all(
            GroupPrincipal(tenant_id=access.tenant_id, group_id=group_id, principal=principal)
            for principal in wanted
        )
        await self._record(
            db, access, "group.principals_update", group_id, {"count": str(len(wanted))}
        )
        return wanted

    async def _ensure_name_free(self, db: AsyncSession, access: OrgAccess, name: str) -> None:
        """Refuse a group name that is already used in the organization."""
        taken = await db.scalar(
            select(Group.id).where(Group.tenant_id == access.tenant_id, Group.name == name.strip())
        )
        if taken is not None:
            raise ConflictError("A group with this name already exists", code="group_name_taken")

    async def _record(
        self,
        db: AsyncSession,
        access: OrgAccess,
        action: str,
        group_id: UUID,
        details: dict[str, str] | None = None,
    ) -> None:
        """Audit a group change."""
        await self._audit.record(
            db,
            AuditEntry(
                action,
                AuditResult.SUCCESS,
                tenant_id=access.tenant_id,
                actor_user_id=access.user_id,
                target_type="group",
                target_id=str(group_id),
                details=details or {},
            ),
        )
