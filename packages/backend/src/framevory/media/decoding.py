import os
import stat
import sys
from pathlib import Path
from typing import BinaryIO

from pydantic import ValidationError

from framevory.config.schema import MediaConfig
from framevory.media.protocol import (
    OUTPUT_BYTES,
    DecodeFailure,
    DecodeLimits,
    DecodeReply,
    DecodeRequest,
    DecodeResult,
    DerivativeFile,
    MediaError,
)
from framevory.media.sandbox import run_confined

DECODER_MODULE = "framevory.media.decoder"


class MediaDecoder:
    """Decode media in a confined child process that has no network and bounded resources."""

    def __init__(self, config: MediaConfig, python: str = sys.executable) -> None:
        self._config = config
        self._argv = (python, "-I", "-m", DECODER_MODULE)

    async def decode(self, input_path: Path, media_type: str, output_dir: Path) -> DecodeResult:
        """Write the thumbnail and preview of a file into a folder and return its metadata."""
        config = self._config
        request = DecodeRequest(
            input_path=str(input_path),
            output_dir=str(output_dir),
            media_type=media_type,
            thumbnail_size=config.thumbnail_size,
            preview_size=config.preview_size,
            max_pixels=config.max_pixels,
            store_location=config.store_location,
            limits=DecodeLimits(
                memory_bytes=config.sandbox.memory_mb * 1024**2,
                cpu_seconds=config.sandbox.cpu_seconds,
                file_bytes=OUTPUT_BYTES,
            ),
        )
        output = await run_confined(
            self._argv, request.model_dump_json().encode(), config.sandbox.timeout_seconds
        )
        try:
            reply = DecodeReply.model_validate_json(output).reply
        except ValidationError as exc:
            raise MediaError("The decoder reply is not readable", code="decoder_failed") from exc
        if isinstance(reply, DecodeFailure):
            raise MediaError(reply.detail, code=reply.code)
        return reply

    @staticmethod
    def read(output_dir: Path, derivative: DerivativeFile) -> bytes:
        """Read a file that the decoder wrote, refusing links, special files and large files."""
        with open_output(output_dir, derivative.file, derivative.size) as file:
            return file.read(OUTPUT_BYTES)


def open_output(output_dir: Path, name: str, size: int) -> BinaryIO:
    """Open a file that a child wrote, refusing links, special files and other sizes."""
    try:
        fd = os.open(output_dir / name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError as exc:
        raise MediaError("The decoder output is missing", code="decoder_failed") from exc
    file = os.fdopen(fd, "rb")
    info = os.fstat(file.fileno())
    if not stat.S_ISREG(info.st_mode) or info.st_size != size:
        file.close()
        raise MediaError("The decoder output is not valid", code="decoder_failed")
    return file
