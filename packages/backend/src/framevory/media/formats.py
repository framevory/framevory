from framevory.storage.media_types import IMAGE_TYPES, VIDEO_TYPES

PILLOW_TYPES = frozenset(
    {
        "image/jpeg",
        "image/png",
        "image/gif",
        "image/webp",
        "image/tiff",
        "image/bmp",
        "image/avif",
        "image/heic",
        "image/heif",
    }
)
RAW_TYPES = frozenset(
    {
        "image/x-adobe-dng",
        "image/x-canon-cr2",
        "image/x-canon-cr3",
        "image/x-nikon-nef",
        "image/x-sony-arw",
        "image/x-olympus-orf",
        "image/x-panasonic-rw2",
        "image/x-fuji-raf",
        "image/x-pentax-pef",
        "image/x-samsung-srw",
    }
)
SVG_TYPE = "image/svg+xml"
DECODED_TYPES = PILLOW_TYPES | RAW_TYPES | {SVG_TYPE}
VIDEO_MEDIA_TYPES = frozenset(VIDEO_TYPES.values())
INDEXED_TYPES = frozenset(IMAGE_TYPES.values()) & DECODED_TYPES


def decoding_type(sniffed: str | None, declared: str | None) -> str | None:
    """Choose how to decode a file: content wins, except for formats built on another one."""
    if sniffed == "image/tiff" and declared in RAW_TYPES:
        return declared
    if sniffed == "video/x-matroska" and declared == "video/webm":
        return declared
    return sniffed
