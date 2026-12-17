import math
import sys
from pathlib import Path

from pydantic import BaseModel, ValidationError

from framevory.config.schema import MediaConfig
from framevory.media.protocol import OUTPUT_BYTES, DecodeFailure, DecodeLimits, MediaError
from framevory.media.sandbox import run_confined
from framevory.media.video_protocol import (
    MAX_AUDIO_CHUNKS,
    AnalysisReply,
    AnalyzeRequest,
    ProbeReply,
    ProbeRequest,
    ProxyReply,
    ProxyRequest,
    ProxyResult,
    VideoAnalysis,
    VideoProbe,
    VideoRequest,
)

VIDEO_MODULE = "framevory.media.video_decoder"


def _parse[R: BaseModel](output: bytes, model: type[R]) -> R:
    """Validate the reply of the child."""
    try:
        return model.model_validate_json(output)
    except ValidationError as exc:
        raise MediaError("The decoder reply is not readable", code="decoder_failed") from exc


def _unwrap[T](reply: T | DecodeFailure) -> T:
    """Return a result or raise the failure that the child reported."""
    if isinstance(reply, DecodeFailure):
        raise MediaError(reply.detail, code=reply.code)
    return reply


class VideoProcessor:
    """Probe, analyze and encode videos in confined child processes."""

    def __init__(self, config: MediaConfig, python: str = sys.executable) -> None:
        self._config = config
        self._argv = (python, "-I", "-m", VIDEO_MODULE)

    async def probe(self, input_path: Path) -> VideoProbe:
        """Read the metadata of a video and refuse videos over the duration limit."""
        sandbox = self._config.sandbox
        request = ProbeRequest(
            input_path=str(input_path),
            store_location=self._config.store_location,
            limits=self._limits(sandbox.cpu_seconds, OUTPUT_BYTES),
        )
        output = await self._run(request, sandbox.timeout_seconds)
        probe = _unwrap(_parse(output, ProbeReply).reply)
        if (probe.duration_ms or 0) > self._config.video.max_duration_seconds * 1000:
            raise MediaError("The video is longer than the limit", code="video_too_long")
        return probe

    async def analyze(
        self, input_path: Path, probe: VideoProbe, output_dir: Path, *, audio: bool
    ) -> VideoAnalysis:
        """Write scene keyframes, the poster and, when asked, audio chunks of a video."""
        video = self._config.video
        duration_ms = self._duration_ms(probe)
        chunk_ms = video.transcription_chunk_seconds * 1000
        chunks = min(MAX_AUDIO_CHUNKS, duration_ms // chunk_ms + 2) if audio else 0
        cpu_seconds, wall_seconds = self._budget(duration_ms)
        request = AnalyzeRequest(
            input_path=str(input_path),
            output_dir=str(output_dir),
            duration_ms=duration_ms,
            origin_us=probe.origin_us,
            rotation=probe.rotation,
            analysis_fps=video.analysis_fps,
            scene_threshold=video.scene_threshold,
            min_scene_ms=round(video.min_scene_seconds * 1000),
            max_segment_ms=video.max_segment_seconds * 1000,
            max_keyframes=video.max_keyframes,
            keyframe_size=video.keyframe_size,
            thumbnail_size=self._config.thumbnail_size,
            preview_size=self._config.preview_size,
            audio_chunks=chunks if probe.audio_codec else 0,
            chunk_ms=chunk_ms,
            limits=self._limits(cpu_seconds, OUTPUT_BYTES),
        )
        return _unwrap(_parse(await self._run(request, wall_seconds), AnalysisReply).reply)

    async def proxy(self, input_path: Path, probe: VideoProbe, output_dir: Path) -> ProxyResult:
        """Encode the playable preview video."""
        video = self._config.video
        duration_ms = self._duration_ms(probe)
        cpu_seconds, wall_seconds = self._budget(duration_ms)
        request = ProxyRequest(
            input_path=str(input_path),
            output_dir=str(output_dir),
            duration_ms=duration_ms,
            origin_us=probe.origin_us,
            rotation=probe.rotation,
            short_side=video.proxy_short_side,
            crf=video.proxy_crf,
            audio_kbps=video.proxy_audio_kbps,
            limits=self._limits(cpu_seconds, video.max_proxy_mb * 1024**2),
        )
        return _unwrap(_parse(await self._run(request, wall_seconds), ProxyReply).reply)

    def _duration_ms(self, probe: VideoProbe) -> int:
        """Return the probed duration, or the limit when the file does not state one."""
        limit = self._config.video.max_duration_seconds * 1000
        return min(probe.duration_ms, limit) if probe.duration_ms else limit

    def _budget(self, duration_ms: int) -> tuple[int, float]:
        """Scale the CPU and wall-clock limits with the duration."""
        sandbox = self._config.sandbox
        extra = self._config.video.cpu_seconds_per_minute * math.ceil(duration_ms / 60_000)
        return sandbox.cpu_seconds + extra, sandbox.timeout_seconds + extra

    def _limits(self, cpu_seconds: int, file_bytes: int) -> DecodeLimits:
        """Return the resource limits of one step."""
        return DecodeLimits(
            memory_bytes=self._config.sandbox.memory_mb * 1024**2,
            cpu_seconds=cpu_seconds,
            file_bytes=file_bytes,
        )

    async def _run(
        self, request: ProbeRequest | AnalyzeRequest | ProxyRequest, wall_seconds: float
    ) -> bytes:
        """Run one step in a confined child."""
        payload = VideoRequest(request=request).model_dump_json().encode()
        return await run_confined(self._argv, payload, wall_seconds)
