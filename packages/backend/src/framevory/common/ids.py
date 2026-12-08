import secrets
import time
from uuid import UUID

_MASK_48 = (1 << 48) - 1
_MASK_62 = (1 << 62) - 1


def uuid7() -> UUID:
    """Return a time-ordered UUID version 7 as defined in RFC 9562."""
    unix_ms = time.time_ns() // 1_000_000
    random_bits = secrets.randbits(74)
    value = (unix_ms & _MASK_48) << 80
    value |= 0x7 << 76
    value |= (random_bits >> 62) << 64
    value |= 0b10 << 62
    value |= random_bits & _MASK_62
    return UUID(int=value)
