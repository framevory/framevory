from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from framevory.auth.models import AuthMethod, User, UserSession, UserStatus
from framevory.auth.tokens import hash_token, new_token
from framevory.common.clock import utcnow
from framevory.config.schema import SecurityConfig

TOUCH_INTERVAL = timedelta(minutes=5)


@dataclass(frozen=True)
class IssuedSession:
    """Secrets returned once to the client when a session starts."""

    session_id: UUID
    user_id: UUID
    token: str
    csrf_token: str
    expires_at: datetime


@dataclass(frozen=True)
class Principal:
    """The authenticated user behind a request."""

    user_id: UUID
    session_id: UUID
    email: str
    display_name: str
    is_instance_admin: bool
    csrf_hash: bytes


class SessionService:
    """Issue, validate, rotate and revoke browser sessions."""

    def __init__(self, security: SecurityConfig, clock: Callable[[], datetime] = utcnow) -> None:
        self._idle = timedelta(hours=security.session_idle_hours)
        self._absolute = timedelta(hours=security.session_absolute_hours)
        self._clock = clock

    async def issue(
        self,
        db: AsyncSession,
        user_id: UUID,
        method: AuthMethod,
        expires_at: datetime | None = None,
    ) -> IssuedSession:
        """Start a session and return its one-time secrets."""
        now = self._clock()
        absolute_end = expires_at or now + self._absolute
        token, csrf_token = new_token(), new_token()
        record = UserSession(
            user_id=user_id,
            token_hash=hash_token(token),
            csrf_hash=hash_token(csrf_token),
            auth_method=method,
            created_at=now,
            last_seen_at=now,
            idle_expires_at=min(now + self._idle, absolute_end),
            expires_at=absolute_end,
        )
        db.add(record)
        await db.flush()
        return IssuedSession(record.id, user_id, token, csrf_token, absolute_end)

    async def authenticate(self, db: AsyncSession, token: str) -> Principal | None:
        """Return the principal for a valid session token, refreshing its idle timeout."""
        row = (
            await db.execute(
                select(UserSession, User)
                .join(User, User.id == UserSession.user_id)
                .where(UserSession.token_hash == hash_token(token))
            )
        ).first()
        if row is None:
            return None
        record, user = row
        now = self._clock()
        if (
            record.revoked_at is not None
            or now >= record.idle_expires_at
            or now >= record.expires_at
            or user.status != UserStatus.ACTIVE
        ):
            return None
        if now - record.last_seen_at >= TOUCH_INTERVAL:
            record.last_seen_at = now
            record.idle_expires_at = min(now + self._idle, record.expires_at)
        return Principal(
            user_id=user.id,
            session_id=record.id,
            email=user.email,
            display_name=user.display_name,
            is_instance_admin=user.is_instance_admin,
            csrf_hash=record.csrf_hash,
        )

    async def rotate(self, db: AsyncSession, principal: Principal) -> IssuedSession:
        """Replace a session with a new one that keeps the same absolute expiry."""
        record = await db.get_one(UserSession, principal.session_id)
        record.revoked_at = self._clock()
        method = AuthMethod(record.auth_method)
        return await self.issue(db, principal.user_id, method, expires_at=record.expires_at)

    async def revoke(self, db: AsyncSession, user_id: UUID, session_id: UUID) -> bool:
        """Revoke one active session that belongs to the user."""
        revoked = await db.scalars(
            update(UserSession)
            .where(
                UserSession.id == session_id,
                UserSession.user_id == user_id,
                UserSession.revoked_at.is_(None),
            )
            .values(revoked_at=self._clock())
            .returning(UserSession.id)
        )
        return revoked.first() is not None

    async def revoke_all(
        self, db: AsyncSession, user_id: UUID, *, keep_session_id: UUID | None = None
    ) -> int:
        """Revoke every active session of a user, optionally keeping the current one."""
        statement = (
            update(UserSession)
            .where(UserSession.user_id == user_id, UserSession.revoked_at.is_(None))
            .values(revoked_at=self._clock())
            .returning(UserSession.id)
        )
        if keep_session_id is not None:
            statement = statement.where(UserSession.id != keep_session_id)
        return len((await db.scalars(statement)).all())

    async def list_active(self, db: AsyncSession, user_id: UUID) -> Sequence[UserSession]:
        """Return the user's sessions that are still valid."""
        now = self._clock()
        return (
            await db.scalars(
                select(UserSession)
                .where(
                    UserSession.user_id == user_id,
                    UserSession.revoked_at.is_(None),
                    UserSession.idle_expires_at > now,
                    UserSession.expires_at > now,
                )
                .order_by(UserSession.created_at.desc())
            )
        ).all()
