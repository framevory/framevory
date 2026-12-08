from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from framevory.auth.models import User, UserStatus
from framevory.common.errors import ConflictError, InvalidInputError

MAX_EMAIL_LENGTH = 320


def normalize_email(email: str) -> str:
    """Return the canonical form used to store and compare email addresses."""
    normalized = email.strip().lower()
    local, _, domain = normalized.partition("@")
    if not local or "." not in domain or len(normalized) > MAX_EMAIL_LENGTH:
        raise InvalidInputError("Enter a valid email address", code="invalid_email")
    return normalized


async def find_user_by_email(db: AsyncSession, email: str) -> User | None:
    """Return the user with this email address, if any."""
    return await db.scalar(select(User).where(User.email == normalize_email(email)))


async def get_user(db: AsyncSession, user_id: UUID) -> User | None:
    """Return a user by id."""
    return await db.get(User, user_id)


async def create_user(
    db: AsyncSession,
    *,
    email: str,
    display_name: str,
    password_hash: str | None,
    is_instance_admin: bool = False,
) -> User:
    """Create an active user; the email address must not be registered yet."""
    if await find_user_by_email(db, email) is not None:
        raise ConflictError("An account with this email address already exists", code="email_taken")
    user = User(
        email=normalize_email(email),
        display_name=display_name.strip(),
        password_hash=password_hash,
        status=UserStatus.ACTIVE,
        is_instance_admin=is_instance_admin,
    )
    db.add(user)
    await db.flush()
    return user
