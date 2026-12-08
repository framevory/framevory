import hashlib
import secrets

TOKEN_BYTES = 32


def new_token() -> str:
    """Return a URL-safe random token with 256 bits of entropy."""
    return secrets.token_urlsafe(TOKEN_BYTES)


def hash_token(token: str) -> bytes:
    """Return the SHA-256 digest stored in place of a token."""
    return hashlib.sha256(token.encode("utf-8")).digest()


def tokens_match(token: str, expected_hash: bytes) -> bool:
    """Compare a presented token with a stored hash in constant time."""
    return secrets.compare_digest(hash_token(token), expected_hash)
