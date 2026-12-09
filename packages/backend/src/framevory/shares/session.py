import base64
import hashlib
import hmac
from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import UUID

from cryptography.hazmat.primitives.hashes import SHA256
from cryptography.hazmat.primitives.kdf.hkdf import HKDF


@dataclass(frozen=True)
class ShareSession:
    """Proof that a browser opened a share link, with the password if it has one."""

    share_id: UUID
    tenant_id: UUID
    expires_at: datetime


class ShareSessionCodec:
    """Sign and check share session cookies with a key derived from the instance secret."""

    def __init__(self, master_key: bytes) -> None:
        self._key = HKDF(
            algorithm=SHA256(), length=32, salt=None, info=b"framevory/share-session/v1"
        ).derive(master_key)

    def encode(self, session: ShareSession) -> str:
        """Return the signed cookie value of a session."""
        payload = f"{session.share_id}.{session.tenant_id}.{int(session.expires_at.timestamp())}"
        return f"{payload}.{self._sign(payload)}"

    def decode(self, value: str, now: datetime) -> ShareSession | None:
        """Return the session of a cookie value, or None if it is forged, damaged or expired."""
        parts = value.split(".")
        if len(parts) != 4:
            return None
        payload = ".".join(parts[:3])
        if not hmac.compare_digest(parts[3], self._sign(payload)):
            return None
        try:
            session = ShareSession(
                UUID(parts[0]), UUID(parts[1]), datetime.fromtimestamp(int(parts[2]), UTC)
            )
        except ValueError:
            return None
        return session if session.expires_at > now else None

    def _sign(self, payload: str) -> str:
        """Return the URL-safe HMAC-SHA256 of a payload."""
        digest = hmac.new(self._key, payload.encode(), hashlib.sha256).digest()
        return base64.urlsafe_b64encode(digest).rstrip(b"=").decode()
