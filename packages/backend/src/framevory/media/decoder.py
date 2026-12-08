import dataclasses
import importlib
import io
import struct
import sys
import warnings
from pathlib import Path
from typing import BinaryIO

import numpy as np
import pi_heif
import rawpy
import resvg_py
from PIL import Image, ImageCms, ImageOps, UnidentifiedImageError

from framevory.media.exif import PhotoMetadata, read_metadata
from framevory.media.formats import RAW_TYPES, SVG_TYPE
from framevory.media.protocol import (
    PREVIEW_FILE,
    RESOURCES_DIR,
    THUMBNAIL_FILE,
    DecodeFailure,
    DecodeReply,
    DecodeRequest,
    DecodeResult,
    DerivativeFile,
    MediaError,
)
from framevory.media.sandbox import Limits, confine
from framevory.media.svg import sanitize_svg

PILLOW_FORMATS: dict[str, tuple[str, ...]] = {
    "image/jpeg": ("JPEG",),
    "image/png": ("PNG",),
    "image/gif": ("GIF",),
    "image/webp": ("WEBP",),
    "image/tiff": ("TIFF",),
    "image/bmp": ("BMP",),
    "image/avif": ("AVIF",),
    "image/heic": ("HEIF",),
    "image/heif": ("HEIF",),
}
MAX_SVG_BYTES = 32 * 1024**2
LAZY_MODULES = ("multiprocessing",)  # rawpy imports it on first use
RAW_FLIP_ORIENTATION = {0: 1, 3: 3, 5: 8, 6: 6}
TRANSPOSE = {
    2: Image.Transpose.FLIP_LEFT_RIGHT,
    3: Image.Transpose.ROTATE_180,
    4: Image.Transpose.FLIP_TOP_BOTTOM,
    5: Image.Transpose.TRANSPOSE,
    6: Image.Transpose.ROTATE_270,
    7: Image.Transpose.TRANSVERSE,
    8: Image.Transpose.ROTATE_90,
}
DECODE_ERRORS = (OSError, SyntaxError, ValueError, EOFError, IndexError, struct.error)
SIXTEEN_BIT_MODES = ("I;16", "I;16L", "I;16B", "I;16N")
SRGB = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB"))


def _open_pillow(
    request: DecodeRequest, source: BinaryIO
) -> tuple[Image.Image, PhotoMetadata, tuple[int, int]]:
    """Decode a raster image, reduced while decoding when the format allows it."""
    try:
        image: Image.Image = Image.open(source, formats=PILLOW_FORMATS[request.media_type])
        width, height = image.size
        metadata = read_metadata(image.getexif(), store_location=request.store_location)
        if image.format in ("JPEG", "MPO"):
            image.draft("RGB", (request.preview_size, request.preview_size))
        image.load()
        image = ImageOps.exif_transpose(image)
    except (Image.DecompressionBombError, Image.DecompressionBombWarning) as exc:
        raise MediaError("The image has too many pixels", code="media_too_large") from exc
    except UnidentifiedImageError as exc:
        raise MediaError("The file content does not match its image type") from exc
    except DECODE_ERRORS as exc:
        raise MediaError("The image data is damaged or incomplete") from exc
    if metadata.orientation in (5, 6, 7, 8):
        width, height = height, width
    return image, metadata, (width, height)


def _raw_metadata(request: DecodeRequest, source: BinaryIO) -> PhotoMetadata:
    """Read EXIF data of TIFF-based raw files; other raw files have none here."""
    try:
        source.seek(0)
        with Image.open(source, formats=("TIFF",)) as container:
            return read_metadata(container.getexif(), store_location=request.store_location)
    except (Image.DecompressionBombError, Image.DecompressionBombWarning, *DECODE_ERRORS):
        return PhotoMetadata()


def _open_raw(
    request: DecodeRequest, source: BinaryIO
) -> tuple[Image.Image, PhotoMetadata, tuple[int, int]]:
    """Use the embedded preview of a raw file when it is large enough, else demosaic."""
    try:
        raw = rawpy.imread(source)
    except (rawpy.LibRawError, *DECODE_ERRORS) as exc:
        raise MediaError("The raw file cannot be read") from exc
    with raw:
        sizes = raw.sizes
        if sizes.width * sizes.height > request.max_pixels:
            raise MediaError("The image has too many pixels", code="media_too_large")
        orientation = RAW_FLIP_ORIENTATION.get(sizes.flip, 1)
        size = (sizes.width, sizes.height)
        if orientation in (6, 8):
            size = (sizes.height, sizes.width)
        image = None
        try:
            thumb = raw.extract_thumb()
            if thumb.format == rawpy.ThumbFormat.JPEG:
                embedded = Image.open(io.BytesIO(thumb.data), formats=("JPEG",))
                embedded.load()
                if max(embedded.size) >= min(request.preview_size, max(size)) // 2:
                    image = _orient(embedded, orientation)
        except (rawpy.LibRawError, UnidentifiedImageError, *DECODE_ERRORS):
            image = None
        if image is None:
            try:
                image = Image.fromarray(
                    raw.postprocess(half_size=True, use_camera_wb=True, output_bps=8)
                )
            except (rawpy.LibRawError, *DECODE_ERRORS) as exc:
                raise MediaError("The raw image data is damaged or incomplete") from exc
    metadata = _raw_metadata(request, source)
    return image, dataclasses.replace(metadata, orientation=orientation), size


def _orient(image: Image.Image, orientation: int) -> Image.Image:
    """Turn an image upright for an EXIF orientation value."""
    method = TRANSPOSE.get(orientation)
    return image.transpose(method) if method is not None else image


def _open_svg(
    request: DecodeRequest, source: BinaryIO
) -> tuple[Image.Image, PhotoMetadata, tuple[int, int]]:
    """Rasterize an SVG document after removing every link to files and URLs."""
    data = source.read(MAX_SVG_BYTES + 1)
    if len(data) > MAX_SVG_BYTES:
        raise MediaError("The SVG document is too large", code="media_too_large")
    document, (width, height) = sanitize_svg(data)
    scale = request.preview_size / max(width, height)
    resources = Path(request.output_dir) / RESOURCES_DIR
    try:
        png = resvg_py.svg_to_bytes(
            svg_string=document,
            width=max(1, round(width * scale)),
            height=max(1, round(height * scale)),
            resources_dir=str(resources),
        )
        image = Image.open(io.BytesIO(png), formats=("PNG",))
        image.load()
    except (UnidentifiedImageError, *DECODE_ERRORS) as exc:
        raise MediaError("The SVG document cannot be drawn") from exc
    return image, PhotoMetadata(), (max(1, round(width)), max(1, round(height)))


def _flatten(image: Image.Image) -> Image.Image:
    """Convert to 8-bit RGB and put transparent areas on white."""
    if image.mode in (*SIXTEEN_BIT_MODES, "I", "F"):
        values = np.asarray(image, dtype=np.float64)
        peak = 65535.0 if image.mode in SIXTEEN_BIT_MODES else max(float(values.max()), 1.0)
        image = Image.fromarray(np.clip(values / peak * 255.0, 0, 255).astype(np.uint8))
    if image.mode in ("P", "PA", "LA", "RGBA") or "transparency" in image.info:
        image = image.convert("RGBA")
        background = Image.new("RGB", image.size, (255, 255, 255))
        background.paste(image, mask=image.getchannel("A"))
        return background
    return image.convert("RGB")


def _to_srgb(image: Image.Image) -> Image.Image:
    """Convert colors to sRGB with the embedded profile when there is a usable one."""
    profile = image.info.get("icc_profile")
    if isinstance(profile, bytes) and image.mode in ("RGB", "CMYK"):
        try:
            converted = ImageCms.profileToProfile(
                image, ImageCms.ImageCmsProfile(io.BytesIO(profile)), SRGB, outputMode="RGB"
            )
        except (ImageCms.PyCMSError, *DECODE_ERRORS, TypeError):
            converted = None
        if converted is not None:
            return converted
    return _flatten(image)


def _fit(image: Image.Image, size: int) -> Image.Image:
    """Return a copy that fits in a square of the given size, never enlarged."""
    copy = image.copy()
    copy.thumbnail((size, size), Image.Resampling.LANCZOS, reducing_gap=3.0)
    return copy


def _save(image: Image.Image, target: BinaryIO, name: str, quality: int) -> DerivativeFile:
    """Write a JPEG without metadata and describe it."""
    image.save(target, "JPEG", quality=quality, optimize=True)
    target.flush()
    return DerivativeFile(file=name, width=image.width, height=image.height, size=target.tell())


def dhash(image: Image.Image) -> int:
    """Return the 64-bit difference hash as a signed integer for a BIGINT column."""
    gray = np.asarray(image.convert("L").resize((9, 8), Image.Resampling.LANCZOS), dtype=np.int16)
    value = 0
    for bit in (gray[:, 1:] > gray[:, :-1]).flatten():
        value = (value << 1) | int(bit)
    return value - (1 << 64) if value >= 1 << 63 else value


def decode(
    request: DecodeRequest, source: BinaryIO, thumbnail: BinaryIO, preview: BinaryIO
) -> DecodeResult:
    """Decode an open file, write its thumbnail and preview, and return its metadata."""
    with warnings.catch_warnings():
        warnings.simplefilter("error", Image.DecompressionBombWarning)
        if request.media_type == SVG_TYPE:
            image, metadata, size = _open_svg(request, source)
        elif request.media_type in RAW_TYPES:
            image, metadata, size = _open_raw(request, source)
        elif request.media_type in PILLOW_FORMATS:
            image, metadata, size = _open_pillow(request, source)
        else:
            raise MediaError(
                f"{request.media_type} files are not supported", code="unsupported_media_type"
            )
    large = _fit(_to_srgb(image), request.preview_size)
    small = _fit(large, request.thumbnail_size)
    return DecodeResult(
        width=size[0],
        height=size[1],
        orientation=metadata.orientation,
        captured_at=metadata.captured_at,
        latitude=metadata.latitude,
        longitude=metadata.longitude,
        phash=dhash(large),
        thumbnail=_save(small, thumbnail, THUMBNAIL_FILE, 80),
        preview=_save(large, preview, PREVIEW_FILE, 85),
    )


def _preload() -> None:
    """Load image plugins and lazily imported modules while files can still be opened."""
    for name in LAZY_MODULES:
        importlib.import_module(name)
    Image.init()
    pi_heif.register_heif_opener()


def main() -> int:
    """Read one request, open its files, confine this process, decode and write one reply."""
    request = DecodeRequest.model_validate_json(sys.stdin.buffer.read())
    limits = request.limits
    Image.MAX_IMAGE_PIXELS = request.max_pixels
    _preload()
    output = Path(request.output_dir)
    (output / RESOURCES_DIR).mkdir(exist_ok=True)
    with (
        Path(request.input_path).open("rb") as source,
        (output / THUMBNAIL_FILE).open("xb") as thumbnail,
        (output / PREVIEW_FILE).open("xb") as preview,
    ):
        confine(Limits(limits.memory_bytes, limits.cpu_seconds, limits.file_bytes))
        try:
            reply = DecodeReply(reply=decode(request, source, thumbnail, preview))
        except MediaError as exc:
            reply = DecodeReply(reply=DecodeFailure(code=exc.code, detail=str(exc)[:500]))
        except MemoryError:
            reply = DecodeReply(
                reply=DecodeFailure(code="decoder_limit", detail="The decoder ran out of memory")
            )
    sys.stdout.write(reply.model_dump_json())
    return 0


if __name__ == "__main__":
    sys.exit(main())
