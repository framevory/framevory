from framevory.common.ids import uuid7


def test_uuid7_has_version_and_variant() -> None:
    """Generated identifiers carry version 7 and the RFC 9562 variant."""
    value = uuid7()
    assert value.version == 7
    assert value.variant == "specified in RFC 4122"


def test_uuid7_is_time_ordered_and_unique() -> None:
    """Identifiers generated later sort after earlier ones."""
    values = [uuid7() for _ in range(1000)]
    assert len(set(values)) == len(values)
    prefixes = [value.int >> 80 for value in values]
    assert prefixes == sorted(prefixes)
