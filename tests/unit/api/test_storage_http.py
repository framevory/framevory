import base64
import hashlib

import pytest
from starlette.exceptions import HTTPException

from framevory.common.errors import InvalidInputError
from framevory.storage.ports import ByteRange
from framevory_api.routes.assets import content_disposition, parse_range
from framevory_api.routes.uploads import parse_sha256_digest


@pytest.mark.parametrize(
    ("header", "expected"),
    [
        (None, None),
        ("bytes=0-9", ByteRange(0, 9)),
        ("bytes=90-", ByteRange(90, 99)),
        ("bytes=-10", ByteRange(90, 99)),
        ("bytes=95-200", ByteRange(95, 99)),
        ("bytes=0-1,5-6", None),
        ("items=0-1", None),
        ("bytes=0-" + "9" * 6000, None),
        ("bytes=" + "9" * 6000 + "-", None),
        ("bytes=-" + "9" * 6000, None),
    ],
)
def test_single_byte_ranges(header: str | None, expected: ByteRange | None) -> None:
    """One byte range is honored; other forms, over-long numbers included, return the whole file."""
    assert parse_range(header, 100) == expected


def test_unsatisfiable_range() -> None:
    """A range past the end is refused with 416."""
    with pytest.raises(HTTPException) as caught:
        parse_range("bytes=100-", 100)
    assert caught.value.status_code == 416


def test_content_digest_header() -> None:
    """The sha-256 member of Content-Digest is read; other forms are refused."""
    digest = hashlib.sha256(b"part").digest()
    value = base64.b64encode(digest).decode()
    assert parse_sha256_digest(f"sha-512=:AAAA:, sha-256=:{value}:") == digest
    for header in (None, "sha-256=abc", f"md5=:{value}:", "sha-256=:AAAA:"):
        with pytest.raises(InvalidInputError):
            parse_sha256_digest(header)


def test_download_names_are_safe() -> None:
    """Quotes and non-ASCII characters cannot break the header."""
    header = content_disposition('Fête "final".jpg')
    assert header.startswith('attachment; filename="F_te _final_.jpg"')
    assert "filename*=UTF-8''F%C3%AAte%20%22final%22.jpg" in header
