import os

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.hashes import SHA256
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

FORMAT_VERSION = b"\x01"
NONCE_BYTES = 12


class SecretBoxError(Exception):
    """Sealed data cannot be opened with this key and context."""


class SecretBox:
    """AES-256-GCM encryption for credentials stored in the database.

    The key derives from the instance secret; the context binds a ciphertext to its owner row.
    """

    def __init__(self, master_key: bytes) -> None:
        key = HKDF(
            algorithm=SHA256(), length=32, salt=None, info=b"framevory/credentials/v1"
        ).derive(master_key)
        self._aead = AESGCM(key)

    def seal(self, plaintext: bytes, *, context: bytes) -> bytes:
        """Encrypt and authenticate plaintext for one context."""
        nonce = os.urandom(NONCE_BYTES)
        return FORMAT_VERSION + nonce + self._aead.encrypt(nonce, plaintext, context)

    def open(self, sealed: bytes, *, context: bytes) -> bytes:
        """Decrypt data sealed for the same context."""
        if not sealed.startswith(FORMAT_VERSION):
            raise SecretBoxError("Unknown sealed data format")
        nonce = sealed[1 : 1 + NONCE_BYTES]
        try:
            return self._aead.decrypt(nonce, sealed[1 + NONCE_BYTES :], context)
        except InvalidTag as exc:
            raise SecretBoxError("Sealed data is not valid for this context") from exc
