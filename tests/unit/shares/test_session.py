from datetime import UTC, datetime, timedelta
from uuid import UUID

from framevory.shares.session import ShareSession, ShareSessionCodec

NOW = datetime(2026, 12, 9, 12, 0, tzinfo=UTC)
SESSION = ShareSession(UUID(int=1), UUID(int=2), NOW + timedelta(hours=1))


def test_a_signed_session_decodes_until_it_expires() -> None:
    """The cookie value carries the share, the organization and the end time."""
    codec = ShareSessionCodec(b"instance-secret")
    value = codec.encode(SESSION)
    assert codec.decode(value, NOW) == SESSION
    assert codec.decode(value, NOW + timedelta(hours=2)) is None


def test_changed_or_foreign_values_are_refused() -> None:
    """Any change to the value, or another instance key, makes the session invalid."""
    codec = ShareSessionCodec(b"instance-secret")
    value = codec.encode(SESSION)
    share, tenant, expires, signature = value.split(".")
    longer = f"{share}.{tenant}.{int(expires) + 3600}.{signature}"
    other = f"{UUID(int=3)}.{tenant}.{expires}.{signature}"
    for forged in (longer, other, value + "x", "a.b.c.d", "", "nonsense"):
        assert codec.decode(forged, NOW) is None
    assert ShareSessionCodec(b"another-secret").decode(value, NOW) is None
