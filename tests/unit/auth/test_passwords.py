import pytest

from framevory.auth.passwords import MAX_PASSWORD_LENGTH, Passwords
from framevory.auth.tokens import hash_token, new_token, tokens_match
from framevory.common.errors import InvalidInputError


@pytest.fixture(scope="module")
def passwords() -> Passwords:
    """Hasher with a 12 character minimum."""
    return Passwords(min_length=12)


def test_hash_verifies_only_the_same_password(passwords: Passwords) -> None:
    """A stored hash accepts the original password and nothing else."""
    stored = passwords.hash("correct horse battery")
    assert stored.startswith("$argon2id$")
    assert passwords.verify(stored, "correct horse battery")
    assert not passwords.verify(stored, "correct horse battery!")


def test_missing_or_corrupt_hash_never_verifies(passwords: Passwords) -> None:
    """Unknown users and damaged hashes fail without raising."""
    assert not passwords.verify(None, "framevory-timing-equalizer")
    assert not passwords.verify("not-a-hash", "anything at all")


@pytest.mark.parametrize(
    ("password", "code"),
    [("short", "password_too_short"), ("x" * (MAX_PASSWORD_LENGTH + 1), "password_too_long")],
)
def test_policy_rejects_bad_lengths(passwords: Passwords, password: str, code: str) -> None:
    """Too short and too long passwords are refused before hashing."""
    with pytest.raises(InvalidInputError) as caught:
        passwords.hash(password)
    assert caught.value.code == code


def test_tokens_are_random_and_compared_by_hash() -> None:
    """Tokens are unique and match only their own hash."""
    first, second = new_token(), new_token()
    assert first != second
    assert len(first) >= 43
    assert tokens_match(first, hash_token(first))
    assert not tokens_match(second, hash_token(first))
