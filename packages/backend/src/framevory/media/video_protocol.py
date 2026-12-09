from datetime import datetime
from typing import Literal, Self

from pydantic import Field, model_validator

from framevory.media.protocol import (
    PREVIEW_FILE,
    THUMBNAIL_FILE,
    DecodeFailure,
    DecodeLimits,
    DerivativeFile,
    Frozen,
)

KEYFRAME_FILE = "keyframe-{:03d}.jpg"
AUDIO_FILE = "audio-{:04d}.ogg"
PROXY_FILE = "proxy.mp4"
MAX_KEYFRAMES = 200
MAX_AUDIO_CHUNKS = 1500
MAX_PROXY_BYTES = 64 * 1024**3
Rotation = Literal[0, 90, 180, 270]


class ProbeRequest(Frozen):
    """Read the container and stream metadata of a video."""

    step: Literal["probe"] = "probe"
    input_path: str
    store_location: bool
    limits: DecodeLimits


class AnalyzeRequest(Frozen):
    """Find scenes, write keyframes, the poster and audio chunks of a probed video."""

    step: Literal["analyze"] = "analyze"
    input_path: str
    output_dir: str
    duration_ms: int = Field(ge=0)
    origin_us: int
    rotation: Rotation = 0
    analysis_fps: float = Field(gt=0, le=30)
    scene_threshold: float = Field(gt=0, le=255)
    min_scene_ms: int = Field(ge=0)
    max_segment_ms: int = Field(ge=1000)
    max_keyframes: int = Field(ge=1, le=MAX_KEYFRAMES)
    keyframe_size: int = Field(ge=16)
    thumbnail_size: int = Field(ge=16)
    preview_size: int = Field(ge=16)
    audio_chunks: int = Field(ge=0, le=MAX_AUDIO_CHUNKS)
    chunk_ms: int = Field(ge=1000)
    limits: DecodeLimits


class ProxyRequest(Frozen):
    """Encode a playable H.264 and AAC copy of a probed video."""

    step: Literal["proxy"] = "proxy"
    input_path: str
    output_dir: str
    duration_ms: int = Field(ge=0)
    origin_us: int
    rotation: Rotation = 0
    short_side: int = Field(ge=16)
    crf: int = Field(ge=0, le=51)
    audio_kbps: int = Field(ge=16, le=512)
    limits: DecodeLimits


class VideoRequest(Frozen):
    """The single message that the video child reads."""

    request: ProbeRequest | AnalyzeRequest | ProxyRequest = Field(discriminator="step")


class VideoProbe(Frozen):
    """Container and stream metadata; sizes are the display sizes."""

    status: Literal["ok"] = "ok"
    container: str = Field(max_length=100)
    duration_ms: int | None = Field(default=None, ge=0)
    origin_us: int = 0
    width: int = Field(ge=1)
    height: int = Field(ge=1)
    rotation: Rotation = 0
    frame_rate: float | None = Field(default=None, gt=0, le=1000)
    video_codec: str = Field(max_length=64)
    audio_codec: str | None = Field(default=None, max_length=64)
    captured_at: datetime | None = None
    latitude: float | None = Field(default=None, ge=-90, le=90)
    longitude: float | None = Field(default=None, ge=-180, le=180)


class SceneOutput(Frozen):
    """One scene segment and its keyframe."""

    start_ms: int = Field(ge=0)
    end_ms: int = Field(ge=1)
    keyframe: DerivativeFile


class AudioOutput(Frozen):
    """One Opus chunk of the audio track and its loudest sample."""

    file: str
    start_ms: int = Field(ge=0)
    end_ms: int = Field(ge=1)
    size: int = Field(ge=1, le=64 * 1024**2)
    peak_dbfs: float = Field(ge=-200, le=20)


class VideoAnalysis(Frozen):
    """Scenes, poster images and audio chunks of an analyzed video."""

    status: Literal["ok"] = "ok"
    duration_ms: int = Field(ge=1)
    phash: int = Field(ge=-(2**63), lt=2**63)
    thumbnail: DerivativeFile
    preview: DerivativeFile
    scenes: list[SceneOutput] = Field(min_length=1, max_length=MAX_KEYFRAMES)
    audio: list[AudioOutput] = Field(default_factory=list, max_length=MAX_AUDIO_CHUNKS)

    @model_validator(mode="after")
    def check_outputs(self) -> Self:
        """Accept only the expected names, in order, so a reply cannot point at other files."""
        if (self.thumbnail.file, self.preview.file) != (THUMBNAIL_FILE, PREVIEW_FILE):
            raise ValueError("unexpected poster file")
        _check_series([scene.keyframe.file for scene in self.scenes], KEYFRAME_FILE)
        _check_series([chunk.file for chunk in self.audio], AUDIO_FILE)
        _check_times([(scene.start_ms, scene.end_ms) for scene in self.scenes], self.duration_ms)
        _check_times([(chunk.start_ms, chunk.end_ms) for chunk in self.audio], None)
        return self


class ProxyResult(Frozen):
    """The encoded preview video."""

    status: Literal["ok"] = "ok"
    file: Literal["proxy.mp4"] = "proxy.mp4"
    width: int = Field(ge=2)
    height: int = Field(ge=2)
    size: int = Field(ge=1, le=MAX_PROXY_BYTES)
    duration_ms: int = Field(ge=0)


class ProbeReply(Frozen):
    """The reply of the probe step."""

    reply: VideoProbe | DecodeFailure = Field(discriminator="status")


class AnalysisReply(Frozen):
    """The reply of the analysis step."""

    reply: VideoAnalysis | DecodeFailure = Field(discriminator="status")


class ProxyReply(Frozen):
    """The reply of the proxy step."""

    reply: ProxyResult | DecodeFailure = Field(discriminator="status")


def _check_series(names: list[str], pattern: str) -> None:
    """Require the names of a numbered series of files, starting at zero."""
    if names != [pattern.format(index) for index in range(len(names))]:
        raise ValueError("unexpected output file")


def _check_times(spans: list[tuple[int, int]], duration_ms: int | None) -> None:
    """Require ordered, non-overlapping spans inside the duration."""
    previous_end = 0
    for start, end in spans:
        if start < previous_end or end <= start:
            raise ValueError("spans are not ordered")
        previous_end = end
    if duration_ms is not None and previous_end > duration_ms:
        raise ValueError("a span ends after the video")
