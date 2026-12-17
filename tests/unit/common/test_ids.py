from itertools import pairwise

from framevory.common.ids import uuid7


def test_uuid7_has_version_and_variant() -> None:
    """Generated identifiers carry version 7 and the RFC 9562 variant."""
    value = uuid7()
    assert value.version == 7
    assert value.variant == "specified in RFC 4122"


def test_uuid7_is_strictly_increasing() -> None:
    """Identifiers generated later sort after earlier ones, even within a millisecond."""
    values = [uuid7() for _ in range(5000)]
    assert all(earlier < later for earlier, later in pairwise(values))
    assert all(value.version == 7 for value in values)
