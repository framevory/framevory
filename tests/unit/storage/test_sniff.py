import pytest

from framevory.storage.media_types import media_type_for
from framevory.storage.sniff import sniff_media_type


@pytest.mark.parametrize(
    ("head", "expected"),
    [
        (b"\xff\xd8\xff\xe0\x00\x10JFIF", "image/jpeg"),
        (b"\x89PNG\r\n\x1a\n\x00\x00", "image/png"),
        (b"RIFF\x00\x00\x00\x00WEBPVP8 ", "image/webp"),
        (b"\x00\x00\x00\x1cftypheic\x00\x00", "image/heic"),
        (b"\x00\x00\x00\x18ftypcrx \x00\x00", "image/x-canon-cr3"),
        (b"\x00\x00\x00\x20ftypisom\x00\x00", "video/mp4"),
        (b"\x00\x00\x00\x14ftypqt  \x00\x00", "video/quicktime"),
        (b"\x1a\x45\xdf\xa3\x01\x00", "video/x-matroska"),
        (b"II*\x00\x08\x00", "image/tiff"),
        (b'<?xml version="1.0"?>\n<svg xmlns="http://www.w3.org/2000/svg">', "image/svg+xml"),
        (b"%PDF-1.7", None),
        (b"#!/bin/sh\n", None),
        (b"<html><script>", None),
    ],
)
def test_sniffing_recognizes_media_only(head: bytes, expected: str | None) -> None:
    """Known image and video signatures are recognized; other content is not."""
    assert sniff_media_type(head) == expected


def test_media_types_follow_the_extension() -> None:
    """Media files are recognized by extension; other files are skipped."""
    assert media_type_for("Holiday/IMG_0001.JPG") == "image/jpeg"
    assert media_type_for("clip.mov") == "video/quicktime"
    assert media_type_for("notes.txt") is None
