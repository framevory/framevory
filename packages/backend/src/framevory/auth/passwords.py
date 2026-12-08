from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

from framevory.common.errors import InvalidInputError

MAX_PASSWORD_LENGTH = 1024


class Passwords:
    """Argon2id hashing with a policy check and timing-safe unknown-user handling."""

    def __init__(self, min_length: int) -> None:
        self._hasher = PasswordHasher()
        self._min_length = min_length
        self._dummy_hash = self._hasher.hash("framevory-timing-equalizer")

    def validate(self, password: str) -> None:
        """Reject passwords that do not meet the length policy."""
        if len(password) < self._min_length:
            raise InvalidInputError(
                f"Password must have at least {self._min_length} characters",
                code="password_too_short",
            )
        if len(password) > MAX_PASSWORD_LENGTH:
            raise InvalidInputError("Password is too long", code="password_too_long")

    def hash(self, password: str) -> str:
        """Validate and hash a new password."""
        self.validate(password)
        return self._hasher.hash(password)

    def verify(self, stored_hash: str | None, password: str) -> bool:
        """Check a password; spend the same effort when no hash exists."""
        try:
            return self._hasher.verify(stored_hash or self._dummy_hash, password) and bool(
                stored_hash
            )
        except (VerifyMismatchError, VerificationError, InvalidHashError):
            return False

    def needs_rehash(self, stored_hash: str) -> bool:
        """Report whether a hash uses outdated parameters."""
        return self._hasher.check_needs_rehash(stored_hash)
