from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from framevory.audit.models import AuditResult
from framevory.audit.service import AuditEntry, AuditLog
from framevory.auth.tokens import hash_token, new_token
from framevory.common.clock import utcnow
from framevory.common.errors import (
    AuthenticationError,
    ConflictError,
    InvalidInputError,
    NotFoundError,
    PermissionDeniedError,
)
from framevory.provisioning.models import ServiceToken, TokenScope

TOKEN_PREFIX = "fvt_"
MAX_NAME_LENGTH = 100
LAST_USED_STEP = timedelta(minutes=1)


@dataclass(frozen=True)
class IssuedServiceToken:
    """A new service token and its secret, shown once."""

    token: ServiceToken
    secret: str


class ServiceTokenService:
    """Create, list, revoke and check instance-level service tokens."""

    def __init__(self, audit: AuditLog, clock: Callable[[], datetime] = utcnow) -> None:
        self._audit = audit
        self._clock = clock

    async def create(
        self, db: AsyncSession, name: str, scopes: Sequence[TokenScope]
    ) -> IssuedServiceToken:
        """Store the hash of a new token; the secret is returned only here."""
        name = name.strip()
        if not 0 < len(name) <= MAX_NAME_LENGTH or not name.isprintable():
            raise InvalidInputError("Use 1 to 100 printable characters", code="invalid_name")
        if not scopes:
            raise InvalidInputError("Give the token at least one scope", code="invalid_scope")
        secret = TOKEN_PREFIX + new_token()
        token = ServiceToken(
            name=name, token_hash=hash_token(secret), scopes=sorted({str(s) for s in scopes})
        )
        db.add(token)
        try:
            await db.flush()
        except IntegrityError as exc:
            raise ConflictError("A token with this name exists", code="token_name_taken") from exc
        await self._record(db, "service_token.create", token)
        return IssuedServiceToken(token, secret)

    async def list_tokens(self, db: AsyncSession) -> Sequence[ServiceToken]:
        """Return the tokens that are not revoked, by name."""
        return (
            await db.scalars(
                select(ServiceToken)
                .where(ServiceToken.revoked_at.is_(None))
                .order_by(ServiceToken.name)
            )
        ).all()

    async def revoke(self, db: AsyncSession, name: str) -> None:
        """Make a token unusable at once."""
        token = await db.scalar(
            select(ServiceToken).where(
                ServiceToken.name == name.strip(), ServiceToken.revoked_at.is_(None)
            )
        )
        if token is None:
            raise NotFoundError("Token not found")
        token.revoked_at = self._clock()
        await self._record(db, "service_token.revoke", token)

    async def authenticate(self, db: AsyncSession, secret: str, scope: TokenScope) -> ServiceToken:
        """Return the active token of a secret that has the scope."""
        token = None
        if secret.startswith(TOKEN_PREFIX):
            token = await db.scalar(
                select(ServiceToken).where(
                    ServiceToken.token_hash == hash_token(secret),
                    ServiceToken.revoked_at.is_(None),
                )
            )
        if token is None:
            raise AuthenticationError("The service token is not valid", code="invalid_token")
        if scope not in token.scopes:
            raise PermissionDeniedError(
                f"The service token has no {scope} scope", code="insufficient_scope"
            )
        now = self._clock()
        if token.last_used_at is None or now - token.last_used_at >= LAST_USED_STEP:
            token.last_used_at = now
        return token

    async def _record(self, db: AsyncSession, action: str, token: ServiceToken) -> None:
        """Audit a token change without its secret."""
        await self._audit.record(
            db,
            AuditEntry(
                action,
                AuditResult.SUCCESS,
                target_type="service_token",
                target_id=str(token.id),
                details={"name": token.name, "scopes": ",".join(token.scopes)},
            ),
        )
