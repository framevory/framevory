import sys
from pathlib import Path

from pydantic import ValidationError

from framevory.config.schema import MediaConfig
from framevory.media.protocol import (
    DecodeFailure,
    DecodeLimits,
    DecodeReply,
    DecodeRequest,
    DecodeResult,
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
                file_bytes=64 * 1024**2,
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
