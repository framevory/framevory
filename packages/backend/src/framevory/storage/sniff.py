SNIFF_BYTES = 512

ISO_BRANDS = {
    b"avif": "image/avif",
    b"avis": "image/avif",
    b"heic": "image/heic",
    b"heix": "image/heic",
    b"hevc": "image/heic",
    b"mif1": "image/heif",
    b"msf1": "image/heif",
    b"crx ": "image/x-canon-cr3",
    b"qt  ": "video/quicktime",
    b"M4V ": "video/x-m4v",
    b"3gp4": "video/3gpp",
    b"3gp5": "video/3gpp",
    b"3gp6": "video/3gpp",
}

ISO_VIDEO_BRANDS = (b"isom", b"iso2", b"iso4", b"iso5", b"iso6", b"mp41", b"mp42", b"avc1", b"dash")


def _sniff_iso(head: bytes) -> str | None:
    """Recognize ISO base media files by their major brand."""
    if head[4:8] != b"ftyp":
        return None
    brand = head[8:12]
    if brand in ISO_BRANDS:
        return ISO_BRANDS[brand]
    return "video/mp4" if brand in ISO_VIDEO_BRANDS else None


def _sniff_svg(head: bytes) -> str | None:
    """Recognize SVG documents, with or without an XML declaration."""
    text = head.lstrip(b"\xef\xbb\xbf \t\r\n").lower()
    if text.startswith(b"<svg") or (text.startswith(b"<?xml") and b"<svg" in text):
        return "image/svg+xml"
    return None


def sniff_media_type(head: bytes) -> str | None:
    """Detect an image or video type from the first bytes; None means not supported media."""
    signatures: tuple[tuple[bytes, str], ...] = (
        (b"\xff\xd8\xff", "image/jpeg"),
        (b"\x89PNG\r\n\x1a\n", "image/png"),
        (b"GIF87a", "image/gif"),
        (b"GIF89a", "image/gif"),
        (b"FUJIFILMCCD-RAW", "image/x-fuji-raf"),
        (b"IIRO", "image/x-olympus-orf"),
        (b"IIRS", "image/x-olympus-orf"),
        (b"IIU\x00", "image/x-panasonic-rw2"),
        (b"II*\x00", "image/tiff"),
        (b"MM\x00*", "image/tiff"),
        (b"BM", "image/bmp"),
        (b"\x1a\x45\xdf\xa3", "video/x-matroska"),
        (b"\x00\x00\x01\xba", "video/mpeg"),
        (b"\x30\x26\xb2\x75\x8e\x66\xcf\x11", "video/x-ms-wmv"),
    )
    for signature, media_type in signatures:
        if head.startswith(signature):
            return media_type
    if head.startswith(b"RIFF") and head[8:12] == b"WEBP":
        return "image/webp"
    if head.startswith(b"RIFF") and head[8:12] == b"AVI ":
        return "video/x-msvideo"
    if len(head) > 188 and head[0] == 0x47 and head[188] == 0x47:
        return "video/mp2t"
    if len(head) > 196 and head[4] == 0x47 and head[196] == 0x47:
        return "video/mp2t"
    return _sniff_iso(head) or _sniff_svg(head)
