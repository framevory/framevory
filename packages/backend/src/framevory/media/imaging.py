from typing import BinaryIO

import numpy as np
from PIL import Image

from framevory.media.protocol import DerivativeFile


def fit(image: Image.Image, size: int) -> Image.Image:
    """Return a copy that fits in a square of the given size, never enlarged."""
    copy = image.copy()
    copy.thumbnail((size, size), Image.Resampling.LANCZOS, reducing_gap=3.0)
    return copy


def save_jpeg(image: Image.Image, target: BinaryIO, name: str, quality: int) -> DerivativeFile:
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
