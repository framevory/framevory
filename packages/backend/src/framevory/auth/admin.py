from collections.abc import Sequence
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from framevory.audit.models import AuditResult
from framevory.audit.service import AuditEntry, AuditLog
from framevory.auth.models import User, UserStatus
from framevory.auth.service import AuthService, IssuedReset
from framevory.auth.sessions import SessionService
from framevory.auth.users import create_user
from framevory.common.errors import ConflictError, NotFoundError
from framevory.orgs.models import Organization


@dataclass(frozen=True)
class UserChanges:
    """Account fields an instance admin can change; None keeps the current value."""

    status: UserStatus | None = None
    is_instance_admin: bool | None = None


class UserAdminService:
    """Instance administration of accounts; grants no access to organization content."""

    def __init__(self, auth: AuthService, sessions: SessionService, audit: AuditLog) -> None:
        self._auth = auth
        self._sessions = sessions
        self._audit = audit

    async def list_users(
        self, db: AsyncSession, *, limit: int, after: UUID | None = None
    ) -> Sequence[User]:
        """Return accounts in creation order, after an optional cursor."""
        statement = select(User).order_by(User.id).limit(limit)
        if after is not None:
            statement = statement.where(User.id > after)
        return (await db.scalars(statement)).all()

    async def create(
        self, db: AsyncSession, actor_id: UUID, email: str, display_name: str
    ) -> tuple[User, IssuedReset]:
        """Create an account without a password and a link to choose one."""
        user = await create_user(db, email=email, display_name=display_name, password_hash=None)
        issued = await self._auth.issue_reset(db, user.id, actor_id)
        await self._record(db, actor_id, "user.create", user.id)
        return user, issued

    async def update(
        self, db: AsyncSession, actor_id: UUID, user_id: UUID, changes: UserChanges
    ) -> User:
        """Enable, disable, promote or demote an account without locking admins out."""
        user = await self._get(db, user_id)
        removes_admin = user.is_instance_admin and (
            changes.is_instance_admin is False or changes.status == UserStatus.DISABLED
        )
        if removes_admin:
            if user_id == actor_id:
                raise ConflictError(
                    "You cannot disable or demote your own account", code="self_lockout"
                )
            await self._ensure_other_admin(db)
        if changes.status is not None:
            user.status = changes.status
            if changes.status == UserStatus.DISABLED:
                await self._sessions.revoke_all(db, user.id)
        if changes.is_instance_admin is not None:
            user.is_instance_admin = changes.is_instance_admin
        details = {
            key: str(value)
            for key, value in (
                ("status", changes.status),
                ("is_instance_admin", changes.is_instance_admin),
            )
            if value is not None
        }
        await self._record(db, actor_id, "user.update", user.id, details)
        return user

    async def issue_reset(self, db: AsyncSession, actor_id: UUID, user_id: UUID) -> IssuedReset:
        """Create a password reset link for an account."""
        user = await self._get(db, user_id)
        return await self._auth.issue_reset(db, user.id, actor_id)

    async def revoke_sessions(self, db: AsyncSession, actor_id: UUID, user_id: UUID) -> int:
        """Sign an account out everywhere."""
        user = await self._get(db, user_id)
        count = await self._sessions.revoke_all(db, user.id)
        await self._record(db, actor_id, "user.sessions_revoke", user.id)
        return count

    async def list_organizations(self, db: AsyncSession) -> Sequence[Organization]:
        """Return every organization; the caller must have set the instance admin context."""
        return (await db.scalars(select(Organization).order_by(Organization.name))).all()

    async def _get(self, db: AsyncSession, user_id: UUID) -> User:
        """Return an account, locked for update, or raise not found."""
        user = await db.get(User, user_id, with_for_update=True)
        if user is None:
            raise NotFoundError("User not found")
        return user

    async def _ensure_other_admin(self, db: AsyncSession) -> None:
        """Refuse changes that would leave the instance without an active admin."""
        admins = await db.scalars(
            select(User.id)
            .where(User.is_instance_admin.is_(True), User.status == UserStatus.ACTIVE)
            .with_for_update()
        )
        if len(admins.all()) <= 1:
            raise ConflictError("The instance needs at least one active admin", code="last_admin")

    async def _record(
        self,
        db: AsyncSession,
        actor_id: UUID,
        action: str,
        user_id: UUID,
        details: dict[str, str] | None = None,
    ) -> None:
        """Audit an instance-level account change."""
        await self._audit.record(
            db,
            AuditEntry(
                action,
                AuditResult.SUCCESS,
                actor_user_id=actor_id,
                target_type="user",
                target_id=str(user_id),
                details=details or {},
            ),
        )
