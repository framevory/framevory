import secrets
import threading
import time
from uuid import UUID

_MASK_48 = (1 << 48) - 1
_MASK_62 = (1 << 62) - 1
_lock = threading.Lock()
_last = 0


def _uuid7_value(unix_ms: int, random_bits: int) -> int:
    """Pack a millisecond timestamp and 74 random bits into a version 7 layout."""
    value = (unix_ms & _MASK_48) << 80
    value |= 0x7 << 76
    value |= (random_bits >> 62) << 64
    value |= 0b10 << 62
    value |= random_bits & _MASK_62
    return value


def uuid7() -> UUID:
    """Return a time-ordered UUID version 7 (RFC 9562), strictly increasing in this process."""
    global _last
    value = _uuid7_value(time.time_ns() // 1_000_000, secrets.randbits(74))
    with _lock:
        if value <= _last:
            value = _next_after(_last)
        _last = value
    return UUID(int=value)


def _next_after(previous: int) -> int:
    """Return the next valid version 7 value after a previous one."""
    random_low = (previous & _MASK_62) + 1
    random_high = (previous >> 64) & 0xFFF
    unix_ms = previous >> 80
    if random_low > _MASK_62:
        random_low = 0
        random_high += 1
        if random_high > 0xFFF:
            random_high = 0
            unix_ms += 1
    return _uuid7_value(unix_ms, (random_high << 62) | random_low)
