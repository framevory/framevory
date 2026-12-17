from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import exists, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from framevory.audit.models import AuditResult
from framevory.audit.service import AuditEntry, AuditLog
from framevory.auth.models import User
from framevory.auth.passwords import Passwords
from framevory.auth.tokens import hash_token, new_token
from framevory.auth.users import create_user
from framevory.common.clock import utcnow
from framevory.common.errors import AuthenticationError, ConflictError
from framevory.orgs.models import Organization
from framevory.orgs.service import OrganizationService
from framevory.system.models import SetupToken

SETUP_LOCK_KEY = 7_270_001  # arbitrary advisory lock id reserved for first-run setup
SETUP_TOKEN_TTL = timedelta(hours=24)


@dataclass(frozen=True)
class SetupRequest:
    """Values for the first instance admin and organization."""

    token: str
    email: str
    display_name: str
    password: str
    organization_name: str
    organization_slug: str


@dataclass(frozen=True)
class SetupResult:
    """The admin and organization created by setup."""

    admin: User
    organization: Organization


class SetupService:
    """First-run setup, authorized by a one-time token from the command line."""

    def __init__(
        self,
        passwords: Passwords,
        organizations: OrganizationService,
        audit: AuditLog,
        clock: Callable[[], datetime] = utcnow,
    ) -> None:
        self._passwords = passwords
        self._organizations = organizations
        self._audit = audit
        self._clock = clock

    async def is_required(self, db: AsyncSession) -> bool:
        """Report whether no instance admin exists yet."""
        return not await db.scalar(select(exists().where(User.is_instance_admin.is_(True))))

    async def create_token(self, db: AsyncSession) -> str:
        """Issue a setup token and invalidate earlier unused ones."""
        if not await self.is_required(db):
            raise ConflictError("Setup is already complete", code="setup_complete")
        now = self._clock()
        await db.execute(update(SetupToken).where(SetupToken.used_at.is_(None)).values(used_at=now))
        token = new_token()
        db.add(SetupToken(token_hash=hash_token(token), expires_at=now + SETUP_TOKEN_TTL))
        return token

    async def complete(self, db: AsyncSession, request: SetupRequest) -> SetupResult:
        """Create the first instance admin and organization exactly once."""
        await db.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": SETUP_LOCK_KEY})
        if not await self.is_required(db):
            raise ConflictError("Setup is already complete", code="setup_complete")
        record = await db.scalar(
            select(SetupToken).where(SetupToken.token_hash == hash_token(request.token))
        )
        now = self._clock()
        if record is None or record.used_at is not None or record.expires_at <= now:
            raise AuthenticationError("The setup token is invalid or expired", code="invalid_token")
        record.used_at = now
        admin = await create_user(
            db,
            email=request.email,
            display_name=request.display_name,
            password_hash=self._passwords.hash(request.password),
            is_instance_admin=True,
        )
        organization = await self._organizations.create(
            db,
            name=request.organization_name,
            slug=request.organization_slug,
            creator_id=admin.id,
        )
        await self._audit.record(
            db, AuditEntry("instance.setup_complete", AuditResult.SUCCESS, actor_user_id=admin.id)
        )
        return SetupResult(admin, organization)
