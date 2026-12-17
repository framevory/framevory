import re
from collections.abc import Sequence
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from framevory.audit.models import AuditResult
from framevory.audit.service import AuditEntry, AuditLog
from framevory.auth.models import User
from framevory.common.errors import ConflictError, InvalidInputError, NotFoundError
from framevory.common.ids import uuid7
from framevory.db.context import set_request_context
from framevory.orgs.access import OrgAccess
from framevory.orgs.models import Membership, Organization, Role

SLUG_PATTERN = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")


class OrganizationService:
    """Organizations and their members."""

    def __init__(self, audit: AuditLog) -> None:
        self._audit = audit

    async def create(
        self, db: AsyncSession, *, name: str, slug: str, creator_id: UUID
    ) -> Organization:
        """Create an organization with the creator as its first admin."""
        if not SLUG_PATTERN.fullmatch(slug):
            raise InvalidInputError(
                "Use lowercase letters, digits and hyphens for the slug", code="invalid_slug"
            )
        tenant_id = uuid7()
        await set_request_context(db, user_id=creator_id, tenant_id=tenant_id)
        organization = Organization(id=tenant_id, name=name.strip(), slug=slug)
        db.add(organization)
        try:
            await db.flush()
        except IntegrityError as exc:
            raise ConflictError("This slug is already in use", code="slug_taken") from exc
        db.add(Membership(tenant_id=tenant_id, user_id=creator_id, role=Role.ADMIN))
        await self._audit.record(
            db,
            AuditEntry(
                "organization.create",
                AuditResult.SUCCESS,
                tenant_id=tenant_id,
                actor_user_id=creator_id,
                target_type="organization",
                target_id=str(tenant_id),
            ),
        )
        return organization

    async def list_for_user(
        self, db: AsyncSession, user_id: UUID
    ) -> Sequence[tuple[Organization, str]]:
        """Return the organizations the user belongs to with the user's role."""
        rows = await db.execute(
            select(Organization, Membership.role)
            .join(Membership, Membership.tenant_id == Organization.id)
            .where(Membership.user_id == user_id, Organization.deleted_at.is_(None))
            .order_by(Organization.name)
        )
        return [(organization, role) for organization, role in rows]

    async def get(self, db: AsyncSession, access: OrgAccess) -> Organization:
        """Return the organization of a verified membership."""
        return await db.get_one(Organization, access.tenant_id)

    async def rename(self, db: AsyncSession, access: OrgAccess, name: str) -> Organization:
        """Change the display name; admins only."""
        access.require(Role.ADMIN)
        organization = await self.get(db, access)
        organization.name = name.strip()
        await self._record(db, access, "organization.update", "organization", access.tenant_id)
        return organization

    async def list_members(
        self, db: AsyncSession, access: OrgAccess
    ) -> Sequence[tuple[Membership, User]]:
        """Return members with their user records."""
        rows = await db.execute(
            select(Membership, User)
            .join(User, User.id == Membership.user_id)
            .where(Membership.tenant_id == access.tenant_id)
            .order_by(User.display_name, User.email)
        )
        return [(membership, user) for membership, user in rows]

    async def change_role(
        self, db: AsyncSession, access: OrgAccess, user_id: UUID, role: Role
    ) -> Membership:
        """Change a member's role, keeping at least one admin."""
        access.require(Role.ADMIN)
        membership = await self._membership(db, access, user_id)
        if membership.role == Role.ADMIN and role != Role.ADMIN:
            await self._ensure_other_admin(db, access)
        membership.role = role
        await self._record(db, access, "member.role_change", "user", user_id, {"role": role})
        return membership

    async def remove_member(self, db: AsyncSession, access: OrgAccess, user_id: UUID) -> None:
        """Remove a member; admins remove anyone and members may leave."""
        if user_id != access.user_id:
            access.require(Role.ADMIN)
        membership = await self._membership(db, access, user_id)
        if membership.role == Role.ADMIN:
            await self._ensure_other_admin(db, access)
        await db.delete(membership)
        await self._record(db, access, "member.remove", "user", user_id)

    async def _membership(self, db: AsyncSession, access: OrgAccess, user_id: UUID) -> Membership:
        """Return a membership of the same organization or raise not found."""
        membership = await db.get(Membership, (access.tenant_id, user_id), with_for_update=True)
        if membership is None:
            raise NotFoundError("Member not found")
        return membership

    async def _ensure_other_admin(self, db: AsyncSession, access: OrgAccess) -> None:
        """Refuse changes that would leave the organization without an admin."""
        admins = await db.scalars(
            select(Membership.user_id)
            .where(Membership.tenant_id == access.tenant_id, Membership.role == Role.ADMIN)
            .with_for_update()
        )
        if len(admins.all()) <= 1:
            raise ConflictError("An organization needs at least one admin", code="last_admin")

    async def _record(
        self,
        db: AsyncSession,
        access: OrgAccess,
        action: str,
        target_type: str,
        target_id: UUID,
        details: dict[str, str] | None = None,
    ) -> None:
        """Audit a successful change inside the organization."""
        await self._audit.record(
            db,
            AuditEntry(
                action,
                AuditResult.SUCCESS,
                tenant_id=access.tenant_id,
                actor_user_id=access.user_id,
                target_type=target_type,
                target_id=str(target_id),
                details=details or {},
            ),
        )
