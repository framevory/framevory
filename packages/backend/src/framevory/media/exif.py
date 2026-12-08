import re
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta, timezone

from PIL import Image

ORIENTATION = 0x0112
EXIF_IFD = 0x8769
GPS_IFD = 0x8825
DATE_TIME_ORIGINAL = 0x9003
DATE_TIME_DIGITIZED = 0x9004
OFFSET_TIME_ORIGINAL = 0x9011
OFFSET_TIME_DIGITIZED = 0x9012
GPS_LATITUDE_REF, GPS_LATITUDE, GPS_LONGITUDE_REF, GPS_LONGITUDE = 1, 2, 3, 4
EXIF_DATE = re.compile(r"^(\d{4}):(\d{2}):(\d{2})[ T](\d{2}):(\d{2}):(\d{2})")
EXIF_OFFSET = re.compile(r"^([+-])(\d{2}):(\d{2})$")
EARLIEST_YEAR, LATEST_YEAR = 1826, 2200


@dataclass(frozen=True)
class PhotoMetadata:
    """What the EXIF data says about orientation, capture time and place."""

    orientation: int | None = None
    captured_at: datetime | None = None
    latitude: float | None = None
    longitude: float | None = None


def _text(value: object) -> str | None:
    """Return an EXIF text value without padding."""
    if isinstance(value, bytes):
        value = value.decode("ascii", "replace")
    return value.strip("\x00 ") if isinstance(value, str) else None


def parse_exif_datetime(value: object, offset: object = None) -> datetime | None:
    """Parse an EXIF date; a missing offset keeps the wall time and stores it as UTC."""
    match = EXIF_DATE.match(_text(value) or "")
    if match is None:
        return None
    year, month, day, hour, minute, second = (int(part) for part in match.groups())
    try:
        parsed = datetime(year, month, day, hour, minute, second)
    except ValueError:
        return None
    if not EARLIEST_YEAR <= parsed.year <= LATEST_YEAR:
        return None
    zone: timezone = UTC
    offset_match = EXIF_OFFSET.match(_text(offset) or "")
    if offset_match is not None:
        sign = -1 if offset_match[1] == "-" else 1
        delta = timedelta(hours=int(offset_match[2]), minutes=int(offset_match[3]))
        if delta <= timedelta(hours=14):
            zone = timezone(sign * delta)
    return parsed.replace(tzinfo=zone).astimezone(UTC)


def _degrees(value: object, reference: object, negative: str) -> float | None:
    """Convert a degrees, minutes, seconds triple to signed decimal degrees."""
    if not isinstance(value, tuple) or len(value) != 3:
        return None
    try:
        degrees, minutes, seconds = (float(part) for part in value)
    except (TypeError, ValueError, ZeroDivisionError):
        return None
    result = degrees + minutes / 60 + seconds / 3600
    return -result if _text(reference) == negative else result


def read_metadata(exif: Image.Exif, *, store_location: bool) -> PhotoMetadata:
    """Read orientation, capture time and, only when allowed, the GPS position."""
    orientation = exif.get(ORIENTATION)
    details = exif.get_ifd(EXIF_IFD)
    captured_at = parse_exif_datetime(
        details.get(DATE_TIME_ORIGINAL), details.get(OFFSET_TIME_ORIGINAL)
    ) or parse_exif_datetime(details.get(DATE_TIME_DIGITIZED), details.get(OFFSET_TIME_DIGITIZED))
    latitude = longitude = None
    if store_location:
        gps = exif.get_ifd(GPS_IFD)
        latitude = _degrees(gps.get(GPS_LATITUDE), gps.get(GPS_LATITUDE_REF), "S")
        longitude = _degrees(gps.get(GPS_LONGITUDE), gps.get(GPS_LONGITUDE_REF), "W")
        if latitude is None or longitude is None or abs(latitude) > 90 or abs(longitude) > 180:
            latitude = longitude = None
    return PhotoMetadata(
        orientation=orientation if isinstance(orientation, int) and 1 <= orientation <= 8 else None,
        captured_at=captured_at,
        latitude=latitude,
        longitude=longitude,
    )
