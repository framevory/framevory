import pytest

from framevory.auth.users import normalize_email
from framevory.common.errors import InvalidInputError


def test_email_is_trimmed_and_lowercased() -> None:
    """Addresses are compared in one canonical form."""
    assert normalize_email("  Ada.Lovelace@Example.COM ") == "ada.lovelace@example.com"


@pytest.mark.parametrize("email", ["", "ada", "@example.com", "ada@localhost", "a" * 330 + "@x.io"])
def test_malformed_email_is_rejected(email: str) -> None:
    """Values that cannot be an address are refused."""
    with pytest.raises(InvalidInputError):
        normalize_email(email)
