import asyncio
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from framevory.audit.models import AuditResult
from framevory.audit.service import AuditEntry, AuditLog
from framevory.auth.models import AuthMethod, PasswordReset, User, UserStatus
from framevory.auth.passwords import Passwords
from framevory.auth.sessions import IssuedSession, Principal, SessionService
from framevory.auth.tokens import hash_token, new_token
from framevory.auth.users import find_user_by_email
from framevory.common.clock import utcnow
from framevory.common.errors import (
    AuthenticationError,
    InvalidInputError,
    PermissionDeniedError,
    RateLimitedError,
)
from framevory.common.ratelimit import FailureLimiter, limiter_key
from framevory.config.schema import SecurityConfig

INVALID_CREDENTIALS = "Invalid email or password"
RECENT_SIGN_IN = timedelta(minutes=10)


@dataclass(frozen=True)
class IssuedReset:
    """A password reset token returned once to the administrator who requested it."""

    token: str
    expires_at: datetime


class AuthService:
    """Password login, logout, password change and administrator-issued resets."""

    def __init__(
        self,
        security: SecurityConfig,
        sessions: SessionService,
        passwords: Passwords,
        limiter: FailureLimiter,
        audit: AuditLog,
        clock: Callable[[], datetime] = utcnow,
    ) -> None:
        self._security = security
        self._sessions = sessions
        self._passwords = passwords
        self._limiter = limiter
        self._audit = audit
        self._clock = clock

    async def login(
        self, db: AsyncSession, email: str, password: str, client_ip: str
    ) -> IssuedSession:
        """Verify credentials under rate limits and start a session."""
        account_key = limiter_key("login-account", email.strip().lower())
        ip_key = limiter_key("login-ip", client_ip)
        try:
            await self._limiter.ensure_allowed(
                {
                    account_key: self._security.login_failures_per_account,
                    ip_key: self._security.login_failures_per_ip,
                }
            )
        except RateLimitedError:
            await self._audit.record_now(
                AuditEntry("auth.login", AuditResult.DENIED, details={"reason": "rate_limited"})
            )
            raise
        user = await _find_login_user(db, email)
        valid = await asyncio.to_thread(
            self._passwords.verify, user.password_hash if user else None, password
        )
        if user is None or not valid or user.status != UserStatus.ACTIVE:
            await self._limiter.register_failure([account_key, ip_key])
            await self._audit.record_now(
                AuditEntry(
                    "auth.login",
                    AuditResult.FAILURE,
                    actor_user_id=user.id if user else None,
                    details={"reason": "invalid_credentials"},
                )
            )
            raise AuthenticationError(INVALID_CREDENTIALS, code="invalid_credentials")
        await self._limiter.reset(account_key)
        if user.password_hash and self._passwords.needs_rehash(user.password_hash):
            user.password_hash = await asyncio.to_thread(self._passwords.hash, password)
        user.last_login_at = self._clock()
        issued = await self._sessions.issue(db, user.id, AuthMethod.PASSWORD)
        await self._audit.record(
            db, AuditEntry("auth.login", AuditResult.SUCCESS, actor_user_id=user.id)
        )
        return issued

    async def logout(self, db: AsyncSession, principal: Principal) -> None:
        """End the current session."""
        await self._sessions.revoke(db, principal.user_id, principal.session_id)
        await self._audit.record(
            db, AuditEntry("auth.logout", AuditResult.SUCCESS, actor_user_id=principal.user_id)
        )

    async def change_password(
        self, db: AsyncSession, principal: Principal, current: str, new: str
    ) -> None:
        """Replace the password and revoke every other session of the user."""
        user = await db.get_one(User, principal.user_id)
        await self._check_password(user, current, "auth.password_change")
        user.password_hash = await asyncio.to_thread(self._passwords.hash, new)
        await self._sessions.revoke_all(db, user.id, keep_session_id=principal.session_id)
        await self._audit.record(
            db, AuditEntry("auth.password_change", AuditResult.SUCCESS, actor_user_id=user.id)
        )

    async def confirm(self, db: AsyncSession, principal: Principal, password: str) -> None:
        """Make sure that the person at the browser is the user, before a critical action.

        A user without a password must have a sign-in of the last minutes.
        """
        user = await db.get_one(User, principal.user_id)
        if user.password_hash is not None:
            await self._check_password(user, password, "auth.confirm")
        elif user.last_login_at is None or self._clock() - user.last_login_at > RECENT_SIGN_IN:
            raise PermissionDeniedError("Sign out and sign in again", code="sign_in_again")

    async def _check_password(self, user: User, password: str, action: str) -> None:
        """Compare the password of a signed-in user under a rate limit."""
        key = limiter_key("password-change", str(user.id))
        await self._limiter.ensure_allowed({key: self._security.login_failures_per_account})
        if not await asyncio.to_thread(self._passwords.verify, user.password_hash, password):
            await self._limiter.register_failure([key])
            await self._audit.record_now(
                AuditEntry(action, AuditResult.FAILURE, actor_user_id=user.id)
            )
            raise AuthenticationError("Current password is wrong", code="invalid_credentials")
        await self._limiter.reset(key)

    async def issue_reset(
        self, db: AsyncSession, user_id: UUID, actor_user_id: UUID | None
    ) -> IssuedReset:
        """Create a single-use reset token, replacing any unused one."""
        now = self._clock()
        await db.execute(
            update(PasswordReset)
            .where(PasswordReset.user_id == user_id, PasswordReset.used_at.is_(None))
            .values(used_at=now)
        )
        token = new_token()
        expires_at = now + timedelta(minutes=self._security.password_reset_ttl_minutes)
        db.add(PasswordReset(user_id=user_id, token_hash=hash_token(token), expires_at=expires_at))
        await self._audit.record(
            db,
            AuditEntry(
                "auth.password_reset_issue",
                AuditResult.SUCCESS,
                actor_user_id=actor_user_id,
                target_type="user",
                target_id=str(user_id),
            ),
        )
        return IssuedReset(token, expires_at)

    async def complete_reset(self, db: AsyncSession, token: str, new_password: str) -> None:
        """Set a new password from a valid reset token and revoke all sessions."""
        now = self._clock()
        reset = await db.scalar(
            select(PasswordReset)
            .where(PasswordReset.token_hash == hash_token(token))
            .with_for_update()
        )
        if reset is None or reset.used_at is not None or reset.expires_at <= now:
            raise InvalidInputError("This reset link is invalid or expired", code="invalid_token")
        user = await db.get_one(User, reset.user_id)
        user.password_hash = await asyncio.to_thread(self._passwords.hash, new_password)
        reset.used_at = now
        await self._sessions.revoke_all(db, user.id)
        await self._audit.record(
            db,
            AuditEntry("auth.password_reset_complete", AuditResult.SUCCESS, actor_user_id=user.id),
        )


async def _find_login_user(db: AsyncSession, email: str) -> User | None:
    """Return the user for a login attempt; malformed addresses match no one."""
    try:
        return await find_user_by_email(db, email)
    except InvalidInputError:
        return None
