from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from framevory.audit.models import AuditResult
from framevory.audit.service import AuditEntry, AuditLog
from framevory.auth.models import User
from framevory.auth.tokens import hash_token, new_token
from framevory.auth.users import normalize_email
from framevory.common.clock import utcnow
from framevory.common.errors import (
    ConflictError,
    InvalidInputError,
    NotFoundError,
    PermissionDeniedError,
)
from framevory.config.schema import SecurityConfig
from framevory.db.context import allow_invitation_lookup, set_request_context
from framevory.orgs.access import OrgAccess
from framevory.orgs.models import Invitation, Membership, Organization, Role

INVALID_INVITATION = "This invitation is invalid, expired or already used"


@dataclass(frozen=True)
class IssuedInvitation:
    """A new invitation and its token, shown once to the inviting admin."""

    invitation: Invitation
    token: str


@dataclass(frozen=True)
class InvitationPreview:
    """What the holder of an invitation token may see before accepting."""

    organization_name: str
    email: str
    role: str
    expires_at: datetime


class InvitationService:
    """Invite people into an organization with single-use, expiring tokens."""

    def __init__(
        self, security: SecurityConfig, audit: AuditLog, clock: Callable[[], datetime] = utcnow
    ) -> None:
        self._ttl = timedelta(hours=security.invitation_ttl_hours)
        self._audit = audit
        self._clock = clock

    async def invite(
        self, db: AsyncSession, access: OrgAccess, email: str, role: Role
    ) -> IssuedInvitation:
        """Create an invitation and revoke earlier pending ones for the same address."""
        access.require(Role.ADMIN)
        return await self.issue(db, access.tenant_id, access.user_id, email, role)

    async def issue(
        self, db: AsyncSession, tenant_id: UUID, actor_id: UUID | None, email: str, role: Role
    ) -> IssuedInvitation:
        """Invite an address into the organization of the current context; no role check."""
        email = normalize_email(email)
        member = await db.scalar(
            select(Membership.user_id)
            .join(User, User.id == Membership.user_id)
            .where(Membership.tenant_id == tenant_id, User.email == email)
        )
        if member is not None:
            raise ConflictError("This person is already a member", code="already_member")
        now = self._clock()
        await db.execute(
            update(Invitation)
            .where(
                Invitation.tenant_id == tenant_id,
                Invitation.email == email,
                Invitation.accepted_at.is_(None),
                Invitation.revoked_at.is_(None),
            )
            .values(revoked_at=now)
        )
        token = new_token()
        invitation = Invitation(
            tenant_id=tenant_id,
            email=email,
            role=role,
            token_hash=hash_token(token),
            expires_at=now + self._ttl,
            created_by=actor_id,
        )
        db.add(invitation)
        await db.flush()
        await self._record(db, tenant_id, actor_id, "invitation.create", invitation)
        return IssuedInvitation(invitation, token)

    async def list_pending(self, db: AsyncSession, access: OrgAccess) -> Sequence[Invitation]:
        """Return invitations that can still be accepted; admins only."""
        access.require(Role.ADMIN)
        return (
            await db.scalars(
                select(Invitation)
                .where(
                    Invitation.tenant_id == access.tenant_id,
                    Invitation.accepted_at.is_(None),
                    Invitation.revoked_at.is_(None),
                    Invitation.expires_at > self._clock(),
                )
                .order_by(Invitation.created_at.desc())
            )
        ).all()

    async def revoke(self, db: AsyncSession, access: OrgAccess, invitation_id: UUID) -> None:
        """Revoke a pending invitation; admins only."""
        access.require(Role.ADMIN)
        invitation = await db.scalar(
            select(Invitation).where(
                Invitation.id == invitation_id,
                Invitation.tenant_id == access.tenant_id,
                Invitation.accepted_at.is_(None),
                Invitation.revoked_at.is_(None),
            )
        )
        if invitation is None:
            raise NotFoundError("Invitation not found")
        invitation.revoked_at = self._clock()
        await self._record(db, access.tenant_id, access.user_id, "invitation.revoke", invitation)

    async def open(self, db: AsyncSession, token: str) -> Invitation:
        """Return the usable invitation for a token, locked for acceptance."""
        token_hash = hash_token(token)
        await allow_invitation_lookup(db, token_hash)
        invitation = await db.scalar(
            select(Invitation).where(Invitation.token_hash == token_hash).with_for_update()
        )
        if (
            invitation is None
            or invitation.accepted_at is not None
            or invitation.revoked_at is not None
            or invitation.expires_at <= self._clock()
        ):
            raise InvalidInputError(INVALID_INVITATION, code="invalid_invitation")
        return invitation

    async def preview(self, db: AsyncSession, token: str) -> InvitationPreview:
        """Describe an invitation to the holder of its token."""
        invitation = await self.open(db, token)
        await set_request_context(db, tenant_id=invitation.tenant_id)
        organization = await db.get_one(Organization, invitation.tenant_id)
        return InvitationPreview(
            organization.name, invitation.email, invitation.role, invitation.expires_at
        )

    async def accept(self, db: AsyncSession, invitation: Invitation, user: User) -> Membership:
        """Join the organization as the invited user."""
        if user.email != invitation.email:
            raise PermissionDeniedError(
                "This invitation was sent to another email address",
                code="invitation_email_mismatch",
            )
        await set_request_context(db, user_id=user.id, tenant_id=invitation.tenant_id)
        membership = await db.get(Membership, (invitation.tenant_id, user.id))
        if membership is None:
            membership = Membership(
                tenant_id=invitation.tenant_id, user_id=user.id, role=invitation.role
            )
            db.add(membership)
        invitation.accepted_at = self._clock()
        invitation.accepted_by = user.id
        await self._record(db, invitation.tenant_id, user.id, "invitation.accept", invitation)
        return membership

    async def _record(
        self,
        db: AsyncSession,
        tenant_id: UUID,
        actor_user_id: UUID | None,
        action: str,
        invitation: Invitation,
    ) -> None:
        """Audit an invitation change without the token or the address."""
        await self._audit.record(
            db,
            AuditEntry(
                action,
                AuditResult.SUCCESS,
                tenant_id=tenant_id,
                actor_user_id=actor_user_id,
                target_type="invitation",
                target_id=str(invitation.id),
                details={"role": invitation.role},
            ),
        )
