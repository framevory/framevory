import re
import zipfile
from datetime import datetime
from typing import IO

ARCHIVE_TYPE = "application/zip"
ZIP_EPOCH = datetime(1980, 1, 1)
_UNSAFE_NAME = re.compile(r"[\x00-\x1f\x7f/\\]")


def safe_name(name: str) -> str:
    """Return a file name without folders or control characters for a ZIP entry."""
    cleaned = _UNSAFE_NAME.sub("_", name).strip().lstrip(".")
    return cleaned[:200] or "file"


class _Sink:
    """A write-only file without seek, so the ZIP writer adds data descriptors."""

    def __init__(self) -> None:
        self.buffer = bytearray()

    def write(self, data: bytes) -> int:
        """Collect bytes until the archive takes them."""
        self.buffer += data
        return len(data)

    def flush(self) -> None:
        """Keep the bytes; the archive takes them."""

    def close(self) -> None:
        """Keep the bytes; the archive takes them."""


class ZipBuffer:
    """A ZIP archive (ZIP64, data descriptors) that keeps its bytes until someone takes them."""

    def __init__(self) -> None:
        self._sink = _Sink()
        self._zip = zipfile.ZipFile(self._sink, "w", allowZip64=True)

    def __len__(self) -> int:
        return len(self._sink.buffer)

    def entry(
        self, name: str, modified: datetime | None = None, *, compress: bool = False
    ) -> IO[bytes]:
        """Open one entry for writing; close it before the next one."""
        info = zipfile.ZipInfo(name, date_time=_zip_time(modified))
        info.compress_type = zipfile.ZIP_DEFLATED if compress else zipfile.ZIP_STORED
        return self._zip.open(info, "w", force_zip64=True)

    def take(self, size: int | None = None) -> bytes:
        """Remove and return the first bytes of the archive, or all that are there."""
        data = bytes(self._sink.buffer[:size])
        del self._sink.buffer[:size]
        return data

    def close(self) -> None:
        """Write the directory of the archive."""
        self._zip.close()


def _zip_time(moment: datetime | None) -> tuple[int, int, int, int, int, int]:
    """Return a ZIP time stamp; ZIP cannot store times before 1980."""
    value = moment.replace(tzinfo=None) if moment is not None else ZIP_EPOCH
    value = max(value, ZIP_EPOCH)
    return (value.year, value.month, value.day, value.hour, value.minute, value.second)
