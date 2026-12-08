import pytest

from framevory.common.crypto import SecretBox, SecretBoxError


def test_sealed_data_opens_only_in_its_context() -> None:
    """A ciphertext is bound to the context it was sealed for."""
    box = SecretBox(b"instance-secret")
    sealed = box.seal(b"access-key", context=b"source:a")
    assert b"access-key" not in sealed
    assert box.open(sealed, context=b"source:a") == b"access-key"
    with pytest.raises(SecretBoxError):
        box.open(sealed, context=b"source:b")


def test_tampering_and_other_keys_are_detected() -> None:
    """Changed bytes or another instance secret cannot open the data."""
    sealed = SecretBox(b"instance-secret").seal(b"value", context=b"c")
    tampered = sealed[:-1] + bytes([sealed[-1] ^ 1])
    with pytest.raises(SecretBoxError):
        SecretBox(b"instance-secret").open(tampered, context=b"c")
    with pytest.raises(SecretBoxError):
        SecretBox(b"other-secret").open(sealed, context=b"c")


def test_each_seal_uses_a_new_nonce() -> None:
    """Sealing the same value twice gives different ciphertexts."""
    box = SecretBox(b"instance-secret")
    assert box.seal(b"v", context=b"c") != box.seal(b"v", context=b"c")
