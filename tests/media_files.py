import io
import struct
import zlib
from collections.abc import Callable
from fractions import Fraction

import pillow_heif
from PIL import Image, ImageDraw

TIFF_SHORT, TIFF_LONG, TIFF_ASCII, TIFF_BYTE, TIFF_SRATIONAL = 3, 4, 2, 1, 10
TIFF_TYPE_SIZES = {TIFF_SHORT: 2, TIFF_LONG: 4, TIFF_ASCII: 1, TIFF_BYTE: 1, TIFF_SRATIONAL: 8}


def picture(width: int = 320, height: int = 240, *, mode: str = "RGB") -> Image.Image:
    """Draw a picture with enough structure for a stable perceptual hash."""
    image = Image.linear_gradient("L").resize((width, height)).convert(mode)
    draw = ImageDraw.Draw(image)
    draw.rectangle((width // 8, height // 6, width // 2, height // 2), fill="red")
    draw.ellipse((width // 2, height // 2, width - 10, height - 10), fill="blue")
    return image


def encode(image: Image.Image, image_format: str, **options: object) -> bytes:
    """Encode an image with Pillow."""
    buffer = io.BytesIO()
    image.save(buffer, image_format, **options)
    return buffer.getvalue()


def jpeg(
    image: Image.Image | None = None,
    *,
    orientation: int | None = None,
    taken: str | None = None,
    offset: str | None = None,
    gps: tuple[float, float] | None = None,
    quality: int = 90,
) -> bytes:
    """Encode a JPEG with optional EXIF orientation, capture time and position."""
    exif = Image.Exif()
    if orientation is not None:
        exif[0x0112] = orientation
    if taken is not None:
        details = exif.get_ifd(0x8769)
        details[0x9003] = taken
        if offset is not None:
            details[0x9011] = offset
    if gps is not None:
        location = exif.get_ifd(0x8825)
        location[1], location[2] = "N" if gps[0] >= 0 else "S", _dms(abs(gps[0]))
        location[3], location[4] = "E" if gps[1] >= 0 else "W", _dms(abs(gps[1]))
    return encode(image or picture(), "JPEG", quality=quality, exif=exif.tobytes())


def _dms(value: float) -> tuple[Fraction, Fraction, Fraction]:
    """Split decimal degrees into degrees, minutes and seconds."""
    degrees = int(value)
    minutes = int((value - degrees) * 60)
    seconds = round(((value - degrees) * 60 - minutes) * 60, 2)
    return Fraction(degrees), Fraction(minutes), Fraction(seconds).limit_denominator(100)


def heic(image: Image.Image | None = None) -> bytes:
    """Encode a HEIC image with the full pillow-heif build used only in tests."""
    buffer = io.BytesIO()
    pillow_heif.from_pillow(image or picture()).save(buffer, format="HEIF", quality=80)
    return buffer.getvalue()


def png16() -> bytes:
    """Encode a 16-bit grayscale PNG."""
    image = picture(mode="L").convert("I").point(lambda value: value * 256).convert("I;16")
    return encode(image, "PNG")


def animated_gif() -> bytes:
    """Encode a two-frame GIF."""
    frames = [picture().convert("P"), picture(mode="L").convert("P")]
    return encode(frames[0], "GIF", save_all=True, append_images=frames[1:], duration=100)


def dng(width: int = 64, height: int = 48) -> bytes:
    """Build a tiny uncompressed CFA DNG that LibRaw decodes."""
    row = struct.pack("<2H", 3000, 1500) * (width // 2)
    other = struct.pack("<2H", 1500, 800) * (width // 2)
    pixels = (row + other) * (height // 2)
    model = b"Framevory Test\x00"
    tags: list[tuple[int, int, int, bytes | None]] = [
        (254, TIFF_LONG, 1, struct.pack("<I", 0)),
        (256, TIFF_LONG, 1, struct.pack("<I", width)),
        (257, TIFF_LONG, 1, struct.pack("<I", height)),
        (258, TIFF_SHORT, 1, struct.pack("<H", 16)),
        (259, TIFF_SHORT, 1, struct.pack("<H", 1)),
        (262, TIFF_SHORT, 1, struct.pack("<H", 32803)),
        (271, TIFF_ASCII, 10, b"Framevory\x00"),
        (272, TIFF_ASCII, len(model), model),
        (273, TIFF_LONG, 1, None),
        (274, TIFF_SHORT, 1, struct.pack("<H", 1)),
        (277, TIFF_SHORT, 1, struct.pack("<H", 1)),
        (278, TIFF_LONG, 1, struct.pack("<I", height)),
        (279, TIFF_LONG, 1, struct.pack("<I", len(pixels))),
        (284, TIFF_SHORT, 1, struct.pack("<H", 1)),
        (33421, TIFF_SHORT, 2, struct.pack("<2H", 2, 2)),
        (33422, TIFF_BYTE, 4, bytes([0, 1, 1, 2])),
        (50706, TIFF_BYTE, 4, bytes([1, 4, 0, 0])),
        (50708, TIFF_ASCII, len(model), model),
        (50717, TIFF_LONG, 1, struct.pack("<I", 4095)),
        (
            50721,
            TIFF_SRATIONAL,
            9,
            struct.pack("<18i", 1, 1, 0, 1, 0, 1, 0, 1, 1, 1, 0, 1, 0, 1, 0, 1, 1, 1),
        ),
        (50778, TIFF_SHORT, 1, struct.pack("<H", 21)),
    ]
    data_offset = 8 + 2 + 12 * len(tags) + 4
    entries, blobs = b"", b""
    for tag, kind, count, value in tags:
        if value is None:
            entries += struct.pack("<HHI", tag, kind, count) + b"\x00\x00\x00\x00"
        elif len(value) <= 4:
            entries += struct.pack("<HHI", tag, kind, count) + value.ljust(4, b"\x00")
        else:
            entries += struct.pack("<HHII", tag, kind, count, data_offset + len(blobs))
            blobs += value + b"\x00" * (len(value) % 2)
    strip = struct.pack("<HHI", 273, TIFF_LONG, 1)
    entries = entries.replace(
        strip + b"\x00" * 4, strip + struct.pack("<I", data_offset + len(blobs))
    )
    ifd = struct.pack("<H", len(tags)) + entries + struct.pack("<I", 0)
    return b"II*\x00" + struct.pack("<I", 8) + ifd + blobs + pixels


def svg(body: str = "", *, width: str = "200", height: str = "100") -> bytes:
    """Build an SVG document with a colored background."""
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink"'
        f' width="{width}" height="{height}" viewBox="0 0 200 100">'
        f'<rect width="200" height="100" fill="#00ff00"/>{body}</svg>'
    ).encode()


def png_bomb(width: int = 50_000, height: int = 50_000) -> bytes:
    """Build a PNG whose header claims a huge size."""
    header = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    chunk = b"IHDR" + header
    data = struct.pack(">I", len(header)) + chunk + struct.pack(">I", zlib.crc32(chunk))
    idat = b"IDAT" + zlib.compress(b"\x00" * 1024)
    data += struct.pack(">I", len(idat) - 4) + idat + struct.pack(">I", zlib.crc32(idat))
    end = b"IEND"
    return (
        b"\x89PNG\r\n\x1a\n"
        + data
        + struct.pack(">I", 0)
        + end
        + struct.pack(">I", zlib.crc32(end))
    )


FORMATS: dict[str, tuple[str, Callable[[], bytes]]] = {
    "photo.jpg": ("image/jpeg", lambda: jpeg()),
    "photo.png": ("image/png", lambda: encode(picture(mode="RGBA"), "PNG")),
    "photo16.png": ("image/png", png16),
    "photo.gif": ("image/gif", animated_gif),
    "photo.webp": ("image/webp", lambda: encode(picture(), "WEBP", quality=80)),
    "photo.tiff": ("image/tiff", lambda: encode(picture(), "TIFF")),
    "photo.bmp": ("image/bmp", lambda: encode(picture(), "BMP")),
    "photo.avif": ("image/avif", lambda: encode(picture(), "AVIF", quality=60)),
    "photo.heic": ("image/heic", lambda: heic()),
    "photo.dng": ("image/x-adobe-dng", lambda: dng()),
    "drawing.svg": ("image/svg+xml", lambda: svg()),
}
