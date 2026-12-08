import re
from xml.etree import ElementTree

from defusedxml import DefusedXmlException
from defusedxml.ElementTree import fromstring

from framevory.media.protocol import MediaError

SVG_NAMESPACE = "http://www.w3.org/2000/svg"
XLINK_NAMESPACE = "http://www.w3.org/1999/xlink"
SAFE_DATA_URL = re.compile(r"^\s*data:image/(png|jpeg|jpg|gif|webp)[;,]", re.IGNORECASE)
LENGTH = re.compile(r"^\s*([0-9]*\.?[0-9]+(?:e[+-]?[0-9]+)?)\s*([a-z]*)\s*$", re.IGNORECASE)
UNITS = {
    "": 1.0,
    "px": 1.0,
    "pt": 4 / 3,
    "pc": 16.0,
    "mm": 96 / 25.4,
    "cm": 96 / 2.54,
    "in": 96.0,
    "em": 16.0,
    "ex": 8.0,
}
DEFAULT_SIZE = 100.0  # px, the size resvg uses when a document has none

ElementTree.register_namespace("", SVG_NAMESPACE)
ElementTree.register_namespace("xlink", XLINK_NAMESPACE)


def _safe_reference(value: str) -> bool:
    """Accept links inside the document and embedded raster images only."""
    return value.strip().startswith("#") or SAFE_DATA_URL.match(value) is not None


def _length(value: str | None) -> float | None:
    """Return a positive absolute length in pixels; percentages are unknown."""
    match = LENGTH.match(value or "")
    if match is None or match[2].lower() not in UNITS:
        return None
    pixels = float(match[1]) * UNITS[match[2].lower()]
    return pixels if pixels > 0 else None


def _view_box(value: str | None) -> tuple[float, float] | None:
    """Return the width and height of a viewBox attribute."""
    parts = re.split(r"[\s,]+", (value or "").strip())
    if len(parts) != 4:
        return None
    try:
        width, height = float(parts[2]), float(parts[3])
    except ValueError:
        return None
    return (width, height) if width > 0 and height > 0 else None


def intrinsic_size(root: ElementTree.Element) -> tuple[float, float]:
    """Return the size the document asks for, from width, height and viewBox."""
    width, height = _length(root.get("width")), _length(root.get("height"))
    box = _view_box(root.get("viewBox"))
    if width and height:
        return width, height
    if box is not None:
        if width:
            return width, width * box[1] / box[0]
        if height:
            return height * box[0] / box[1], height
        return box
    return width or DEFAULT_SIZE, height or DEFAULT_SIZE


def sanitize_svg(data: bytes) -> tuple[str, tuple[float, float]]:
    """Remove links to files and URLs and return the document with its intrinsic size."""
    try:
        root = fromstring(data)
    except DefusedXmlException as exc:
        raise MediaError(
            "SVG entities and external references are not supported",
            code="unsupported_media_type",
        ) from exc
    except ElementTree.ParseError as exc:
        raise MediaError("The SVG document is not valid XML") from exc
    if root.tag != f"{{{SVG_NAMESPACE}}}svg":
        raise MediaError("The document is not an SVG image", code="unsupported_media_type")
    for element in root.iter():
        for attribute in [name for name in element.attrib if name.rsplit("}", 1)[-1] == "href"]:
            if not _safe_reference(element.attrib[attribute]):
                del element.attrib[attribute]
    return ElementTree.tostring(root, encoding="unicode"), intrinsic_size(root)
