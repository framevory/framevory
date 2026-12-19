import importlib
import math
import os
import pkgutil
import re
import sys
from collections.abc import Callable, Iterator
from contextlib import ExitStack
from datetime import UTC, datetime, timedelta
from fractions import Fraction
from functools import partial
from pathlib import Path
from typing import BinaryIO

import av
import av.stream
import av.video.stream
import numpy as np
import numpy.typing as npt
from av.audio.frame import AudioFrame
from av.audio.stream import AudioStream
from av.container import InputContainer, OutputContainer
from av.video.frame import VideoFrame
from av.video.stream import VideoStream
from PIL import Image
from pydantic import BaseModel

from framevory.media.imaging import dhash, fit, save_jpeg
from framevory.media.protocol import PREVIEW_FILE, THUMBNAIL_FILE, DecodeFailure, MediaError
from framevory.media.sandbox import Limits, confine
from framevory.media.scenes import ContentDetector, PlannedSegment, plan_segments, poster_index
from framevory.media.video_protocol import (
    AUDIO_FILE,
    KEYFRAME_FILE,
    PROXY_FILE,
    AnalysisReply,
    AnalyzeRequest,
    AudioOutput,
    ProbeReply,
    ProbeRequest,
    ProxyReply,
    ProxyRequest,
    ProxyResult,
    Rotation,
    SceneOutput,
    VideoAnalysis,
    VideoProbe,
    VideoRequest,
)

CODEC_THREADS = 2
ANALYSIS_SIZE = (64, 48)
AUDIO_RATE = 16_000
AUDIO_BITRATE = 24_000
PROXY_AUDIO_RATE = 48_000
PROXY_TIME_BASE = Fraction(1, 90_000)
DURATION_SLACK_MS = 10_000
SEEK_TOLERANCE_MS = 20
SILENT_DBFS = -120.0
EXTRA_OPEN_FILES = 32
SKIPPED_MODULES = frozenset({"av.__main__", "av.datasets"})
EARLIEST_CAPTURE = datetime(1971, 1, 1, tzinfo=UTC)
ISO6709 = re.compile(r"^([+-]\d{1,2}(?:\.\d+)?)([+-]\d{1,3}(?:\.\d+)?)")
LOCATION_KEYS = ("com.apple.quicktime.location.ISO6709", "location", "location-eng")
TRANSPOSE = {
    90: Image.Transpose.ROTATE_90,
    180: Image.Transpose.ROTATE_180,
    270: Image.Transpose.ROTATE_270,
}
Reply = ProbeReply | AnalysisReply | ProxyReply
AV_ERRORS = (av.FFmpegError, ValueError, ZeroDivisionError, OverflowError, EOFError)


def _open(source: BinaryIO) -> InputContainer:
    """Open a container from a file object, so FFmpeg reads only that file."""
    source.seek(0)
    try:
        return av.open(source, mode="r")
    except AV_ERRORS as exc:
        raise MediaError("The video container cannot be read") from exc


def _video_stream(container: InputContainer) -> VideoStream:
    """Return the first video track that is not cover art, ready for decoding."""
    for stream in container.streams.video:
        if stream.disposition & av.stream.Disposition.attached_pic:
            continue
        if stream.codec_context is None:
            raise MediaError("The video codec is not supported", code="unsupported_codec")
        stream.codec_context.thread_count = CODEC_THREADS
        return stream
    raise MediaError("The file has no video track")


def _time_ms(frame: VideoFrame | AudioFrame, origin_us: int) -> int | None:
    """Return the time of a frame from the start of the file."""
    if frame.time is None:
        return None
    return max(0, round(frame.time * 1000 - origin_us / 1000))


def _display_size(stream: VideoStream) -> tuple[int, int]:
    """Return the stored size with non-square pixels made square."""
    width, height = stream.codec_context.width, stream.codec_context.height
    ratio = stream.sample_aspect_ratio
    if ratio is not None and ratio > 0 and ratio != 1:
        width = max(1, round(width * ratio))
    return width, height


def _rotation(frame: VideoFrame) -> Rotation:
    """Return the counterclockwise turn that makes a frame upright."""
    turn = round(frame.rotation / 90) * 90 % 360
    return 90 if turn == 90 else 180 if turn == 180 else 270 if turn == 270 else 0


def _render(
    frame: VideoFrame, size: tuple[int, int], limit: int, rotation: Rotation
) -> Image.Image:
    """Scale a frame to fit a square at display aspect, then turn it upright."""
    scale = min(1.0, limit / max(size))
    width, height = max(1, round(size[0] * scale)), max(1, round(size[1] * scale))
    image = Image.fromarray(frame.reformat(width=width, height=height, format="rgb24").to_ndarray())
    method = TRANSPOSE.get(rotation)
    return image.transpose(method) if method is not None else image


def _hsv(frame: VideoFrame) -> npt.NDArray[np.int16]:
    """Return a small HSV copy of a frame for the content detector."""
    width, height = ANALYSIS_SIZE
    image = Image.fromarray(frame.reformat(width=width, height=height, format="rgb24").to_ndarray())
    return np.asarray(image.convert("HSV"), dtype=np.int16)


def _captured_at(value: str | None) -> datetime | None:
    """Read a QuickTime or Matroska creation time; times without a zone are UTC."""
    if not value:
        return None
    try:
        moment = datetime.fromisoformat(value.strip().replace(" ", "T"))
    except ValueError:
        return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=UTC)
    if moment < EARLIEST_CAPTURE or moment > datetime.now(UTC) + timedelta(days=1):
        return None
    return moment.astimezone(UTC)


def parse_iso6709(value: str | None) -> tuple[float, float] | None:
    """Read the latitude and longitude of an ISO 6709 location in decimal degrees."""
    match = ISO6709.match(value or "")
    if match is None:
        return None
    latitude, longitude = float(match.group(1)), float(match.group(2))
    if abs(latitude) > 90 or abs(longitude) > 180:
        return None
    return latitude, longitude


def probe(request: ProbeRequest, source: BinaryIO) -> VideoProbe:
    """Read metadata and decode the first frame, which also gives the rotation."""
    with _open(source) as container:
        stream = _video_stream(container)
        first = next(_frames(container, stream), None)
        if first is None:
            raise MediaError("The video has no readable frames")
        rotation = _rotation(first)
        width, height = _display_size(stream)
        if rotation in (90, 270):
            width, height = height, width
        metadata = {**stream.metadata, **container.metadata}
        location = None
        if request.store_location:
            location = next(
                filter(None, (parse_iso6709(metadata.get(key)) for key in LOCATION_KEYS)), None
            )
        audio = container.streams.audio[0] if container.streams.audio else None
        rate = stream.average_rate
        return VideoProbe(
            container=container.format.name[:100],
            duration_ms=_duration_ms(container, stream),
            origin_us=container.start_time or 0,
            width=width,
            height=height,
            rotation=rotation,
            frame_rate=float(rate) if rate and 0 < rate <= 1000 else None,
            video_codec=stream.codec_context.name[:64],
            audio_codec=audio.codec_context.name[:64] if audio and audio.codec_context else None,
            captured_at=_captured_at(metadata.get("creation_time")),
            latitude=location[0] if location else None,
            longitude=location[1] if location else None,
        )


def _duration_ms(container: InputContainer, stream: VideoStream) -> int | None:
    """Return the duration of the container, or of the video track when it has none."""
    if container.duration is not None and container.duration > 0:
        return int(container.duration // 1000)
    if stream.duration is not None and stream.time_base is not None and stream.duration > 0:
        return int(stream.duration * stream.time_base * 1000)
    return None


def _frames(container: InputContainer, stream: VideoStream) -> Iterator[VideoFrame]:
    """Decode the video track and skip damaged packets."""
    for packet in container.demux(stream):
        try:
            frames = packet.decode()
        except AV_ERRORS:
            continue
        for frame in frames:
            if isinstance(frame, VideoFrame):
                yield frame


class AudioChunks:
    """Write the audio track as mono 16 kHz Opus files of a fixed length."""

    def __init__(self, files: list[BinaryIO], chunk_ms: int) -> None:
        self._files = files
        self._chunk_samples = chunk_ms * AUDIO_RATE // 1000
        self._resampler = av.AudioResampler(format="s16", layout="mono", rate=AUDIO_RATE)
        self._index = -1
        self._current: tuple[OutputContainer, AudioStream] | None = None
        self._base_ms: int | None = None
        self._chunk_written = 0
        self._written = 0
        self._peak = 0
        self.outputs: list[AudioOutput] = []

    def add(self, frame: AudioFrame, time_ms: int) -> None:
        """Resample and encode one decoded frame."""
        if self._base_ms is None:
            self._base_ms = time_ms
        frame.pts = None
        for resampled in self._resampler.resample(frame):
            self._write(resampled)

    def close(self) -> list[AudioOutput]:
        """Flush the last chunk and describe every chunk."""
        for resampled in self._resampler.resample(None):
            self._write(resampled)
        self._finish()
        return self.outputs

    def _ms(self, samples: int) -> int:
        """Return the file time of a sample position."""
        return (self._base_ms or 0) + samples * 1000 // AUDIO_RATE

    def _write(self, frame: AudioFrame) -> None:
        """Encode a resampled frame, starting a new chunk when the current one is full."""
        current = self._current
        if current is None or self._chunk_written >= self._chunk_samples:
            self._finish()
            if self._index + 1 >= len(self._files):
                return
            current = self._start()
        output, stream = current
        samples = frame.to_ndarray()
        if samples.size:
            self._peak = max(self._peak, int(np.abs(samples.astype(np.int32)).max()))
        frame.pts = self._chunk_written
        frame.time_base = Fraction(1, AUDIO_RATE)
        for packet in stream.encode(frame):
            output.mux(packet)
        self._chunk_written += frame.samples
        self._written += frame.samples

    def _start(self) -> tuple[OutputContainer, AudioStream]:
        """Open the next chunk file as an Ogg Opus stream."""
        self._index += 1
        output = av.open(self._files[self._index], mode="w", format="ogg")
        stream = output.add_stream("libopus", rate=AUDIO_RATE, layout="mono")
        stream.codec_context.bit_rate = AUDIO_BITRATE
        self._current = output, stream
        self._chunk_written = 0
        self._peak = 0
        return self._current

    def _finish(self) -> None:
        """Close the current chunk and record it."""
        if self._current is None:
            return
        output, stream = self._current
        for packet in stream.encode(None):
            output.mux(packet)
        output.close()
        self._current = None
        file = self._files[self._index]
        file.flush()
        size = file.seek(0, os.SEEK_END)
        end_ms = self._ms(self._written)
        start_ms = self._ms(self._written - self._chunk_written)
        self.outputs.append(
            AudioOutput(
                file=AUDIO_FILE.format(self._index),
                start_ms=start_ms,
                end_ms=max(end_ms, start_ms + 1),
                size=size,
                peak_dbfs=20 * math.log10(self._peak / 32768) if self._peak else SILENT_DBFS,
            )
        )


def _scan(
    container: InputContainer,
    stream: VideoStream,
    request: AnalyzeRequest,
    detector: ContentDetector,
    audio: AudioChunks | None,
) -> tuple[int, int]:
    """Decode every frame once; return where the video track and the audio track end."""
    limit_ms = request.duration_ms + DURATION_SLACK_MS
    audio_stream = container.streams.audio[0] if audio is not None else None
    streams = [stream] if audio_stream is None else [stream, audio_stream]
    video_end = audio_end = 0
    frames = 0
    for packet in container.demux(*streams):
        try:
            decoded = packet.decode()
        except AV_ERRORS:
            continue
        for frame in decoded:
            if not isinstance(frame, VideoFrame | AudioFrame):
                continue
            time_ms = _time_ms(frame, request.origin_us)
            if time_ms is None:
                continue
            if time_ms > limit_ms:
                return video_end, audio_end
            if isinstance(frame, VideoFrame):
                frames += 1
                video_end = max(video_end, time_ms + _frame_ms(frame, stream))
                if detector.wants(time_ms):
                    detector.add(time_ms, _hsv(frame))
            elif audio is not None:
                audio.add(frame, time_ms)
                audio_end = max(audio_end, time_ms + frame.samples * 1000 // frame.sample_rate)
    if frames == 0:
        raise MediaError("The video has no readable frames")
    return video_end, audio_end


def _frame_ms(frame: VideoFrame, stream: VideoStream) -> int:
    """Return how long a frame is shown."""
    if frame.duration and frame.time_base:
        return max(1, round(frame.duration * frame.time_base * 1000))
    rate = stream.average_rate
    return max(1, round(1000 / rate)) if rate and rate > 0 else 40


def _seek_frame(
    container: InputContainer, stream: VideoStream, time_ms: int, origin_us: int
) -> VideoFrame | None:
    """Seek to the keyframe before a time and decode up to it."""
    try:
        container.seek(origin_us + time_ms * 1000, backward=True)
        for frame in container.decode(stream):
            current = _time_ms(frame, origin_us)
            if current is not None and current >= time_ms - SEEK_TOLERANCE_MS:
                return frame
    except AV_ERRORS:
        return None
    return None


def _capture(
    source: BinaryIO,
    segments: list[PlannedSegment],
    poster: int,
    request: AnalyzeRequest,
) -> dict[int, Image.Image]:
    """Render the keyframe of every segment, by seeking and else by one decoding pass."""
    images: dict[int, Image.Image] = {}

    def render(index: int, frame: VideoFrame, size: tuple[int, int]) -> None:
        limit = request.preview_size if index == poster else request.keyframe_size
        images[index] = _render(frame, size, limit, request.rotation)

    with _open(source) as container:
        stream = _video_stream(container)
        size = _display_size(stream)
        for index, segment in enumerate(segments):
            frame = _seek_frame(container, stream, segment.keyframe_ms, request.origin_us)
            if frame is not None:
                render(index, frame, size)
    missing = [(segment.keyframe_ms, index) for index, segment in enumerate(segments)]
    missing = [item for item in missing if item[1] not in images]
    if missing:
        with _open(source) as container:
            stream = _video_stream(container)
            size = _display_size(stream)
            for frame in _frames(container, stream):
                current = _time_ms(frame, request.origin_us)
                while missing and current is not None and current >= missing[0][0]:
                    render(missing.pop(0)[1], frame, size)
                if not missing:
                    break
    return images


def analyze(
    request: AnalyzeRequest,
    source: BinaryIO,
    keyframes: list[BinaryIO],
    poster_files: tuple[BinaryIO, BinaryIO],
    chunks: list[BinaryIO],
) -> VideoAnalysis:
    """Find scenes, write their keyframes, the poster and the audio chunks."""
    detector = ContentDetector(request.scene_threshold, max(1, round(1000 / request.analysis_fps)))
    with _open(source) as container:
        stream = _video_stream(container)
        audio = (
            AudioChunks(chunks, request.chunk_ms) if chunks and container.streams.audio else None
        )
        video_end, audio_end = _scan(container, stream, request, detector, audio)
        outputs = audio.close() if audio is not None else []
    segments = plan_segments(
        detector.cuts,
        video_end,
        min_scene_ms=request.min_scene_ms,
        max_keyframes=request.max_keyframes,
        max_segment_ms=request.max_segment_ms,
    )
    poster = poster_index(segments)
    images = _capture(source, segments, poster, request)
    if not images:
        raise MediaError("No frame of the video can be read")
    scenes = []
    for index, segment in enumerate(segments):
        image = images.get(index)
        if image is None:
            image = images[min(images, key=lambda key: abs(key - index))]
        keyframe = save_jpeg(
            fit(image, request.keyframe_size), keyframes[index], KEYFRAME_FILE.format(index), 80
        )
        scenes.append(
            SceneOutput(start_ms=segment.start_ms, end_ms=segment.end_ms, keyframe=keyframe)
        )
    large = fit(images[poster if poster in images else min(images)], request.preview_size)
    thumbnail, preview = poster_files
    return VideoAnalysis(
        duration_ms=max(video_end, audio_end, 1),
        phash=dhash(large),
        thumbnail=save_jpeg(fit(large, request.thumbnail_size), thumbnail, THUMBNAIL_FILE, 80),
        preview=save_jpeg(large, preview, PREVIEW_FILE, 85),
        scenes=scenes,
        audio=outputs,
    )


def proxy_size(size: tuple[int, int], short_side: int) -> tuple[int, int]:
    """Scale a display size so that its shorter side fits, with even sides for H.264."""
    width, height = size
    scale = min(1.0, short_side / min(size))
    return max(2, round(width * scale / 2) * 2), max(2, round(height * scale / 2) * 2)


def proxy(request: ProxyRequest, source: BinaryIO, target: BinaryIO) -> ProxyResult:
    """Encode an H.264 and AAC MP4 that keeps the timeline and the rotation of the original."""
    with _open(source) as container:
        stream = _video_stream(container)
        audio_in = container.streams.audio[0] if container.streams.audio else None
        rotation = request.rotation
        width, height = proxy_size(_display_size(stream), request.short_side)
        with av.open(target, mode="w", format="mp4") as output:
            video = output.add_stream("libx264", rate=stream.average_rate or 30)
            video.time_base = PROXY_TIME_BASE
            codec = video.codec_context
            codec.width, codec.height, codec.pix_fmt = width, height, "yuv420p"
            codec.time_base = PROXY_TIME_BASE
            codec.thread_count = CODEC_THREADS
            codec.options = {"crf": str(request.crf), "preset": "veryfast"}
            if rotation:
                video.set_display_rotation(rotation)
            encoder = ProxyAudio(output, audio_in, request) if audio_in is not None else None
            end_ms = _encode(container, stream, audio_in, video, encoder, output, request)
            for packet in video.encode(None):
                output.mux(packet)
            if encoder is not None:
                encoder.flush()
    size = target.seek(0, os.SEEK_END)
    if rotation in (90, 270):
        width, height = height, width
    return ProxyResult(width=width, height=height, size=size, duration_ms=end_ms)


class ProxyAudio:
    """Encode the audio track of the proxy as AAC at 48 kHz."""

    def __init__(
        self,
        output: OutputContainer,
        source: AudioStream,
        request: ProxyRequest,
    ) -> None:
        layout = "stereo" if (source.codec_context.channels or 1) >= 2 else "mono"
        self._output = output
        self._stream = output.add_stream("aac", rate=PROXY_AUDIO_RATE, layout=layout)
        self._stream.codec_context.bit_rate = request.audio_kbps * 1000
        self._resampler = av.AudioResampler(format="fltp", layout=layout, rate=PROXY_AUDIO_RATE)
        self._samples = 0
        self._started = False

    def add(self, frame: AudioFrame, time_ms: int) -> None:
        """Resample and encode one frame; the first one sets the offset to the video."""
        if not self._started:
            self._samples = time_ms * PROXY_AUDIO_RATE // 1000
            self._started = True
        frame.pts = None
        for resampled in self._resampler.resample(frame):
            self._encode(resampled)

    def flush(self) -> None:
        """Encode what the resampler and the encoder still hold."""
        if self._started:
            for resampled in self._resampler.resample(None):
                self._encode(resampled)
        for packet in self._stream.encode(None):
            self._output.mux(packet)

    def _encode(self, frame: AudioFrame) -> None:
        """Stamp a frame after the previous one and encode it."""
        frame.pts = self._samples
        frame.time_base = Fraction(1, PROXY_AUDIO_RATE)
        self._samples += frame.samples
        for packet in self._stream.encode(frame):
            self._output.mux(packet)


def _encode(
    container: InputContainer,
    stream: VideoStream,
    audio_in: AudioStream | None,
    video: av.video.stream.VideoStream,
    audio: ProxyAudio | None,
    output: OutputContainer,
    request: ProxyRequest,
) -> int:
    """Encode every frame with its original time; return where the video ends."""
    limit_ms = request.duration_ms + DURATION_SLACK_MS
    streams = [stream] if audio_in is None else [stream, audio_in]
    last_pts = -1
    end_ms = 0
    for packet in container.demux(*streams):
        try:
            decoded = packet.decode()
        except AV_ERRORS:
            continue
        for frame in decoded:
            if not isinstance(frame, VideoFrame | AudioFrame):
                continue
            time_ms = _time_ms(frame, request.origin_us)
            if time_ms is None or time_ms > limit_ms:
                continue
            if isinstance(frame, AudioFrame):
                if audio is not None:
                    audio.add(frame, time_ms)
                continue
            pts = round(Fraction(time_ms, 1000) / PROXY_TIME_BASE)
            if pts <= last_pts:
                continue
            codec = video.codec_context
            scaled = frame.reformat(width=codec.width, height=codec.height, format="yuv420p")
            scaled.pts, scaled.time_base = pts, PROXY_TIME_BASE
            last_pts = pts
            end_ms = time_ms + _frame_ms(frame, stream)
            for out in video.encode(scaled):
                output.mux(out)
    return end_ms


def _failure(exc: BaseException) -> DecodeFailure:
    """Turn an error of the video libraries into a failure reply."""
    if isinstance(exc, MediaError):
        return DecodeFailure(code=exc.code, detail=str(exc)[:500])
    if isinstance(exc, MemoryError):
        return DecodeFailure(code="decoder_limit", detail="The decoder ran out of memory")
    return DecodeFailure(code="media_corrupt", detail="The video data is damaged or incomplete")


def _respond(reply_type: type[Reply], step: Callable[[], BaseModel]) -> str:
    """Run a step and serialize its result or its failure."""
    try:
        result: BaseModel = step()
    except (MediaError, MemoryError, *AV_ERRORS) as exc:
        result = _failure(exc)
    return reply_type.model_validate({"reply": result}).model_dump_json()


def _prepare(
    request: ProbeRequest | AnalyzeRequest | ProxyRequest, source: BinaryIO, stack: ExitStack
) -> tuple[Callable[[], BaseModel], type[Reply], int]:
    """Open the output files of a step before the process is confined; count open files."""
    if isinstance(request, ProbeRequest):
        return partial(probe, request, source), ProbeReply, 1
    output = Path(request.output_dir)

    def create(name: str) -> BinaryIO:
        return stack.enter_context((output / name).open("xb"))

    if isinstance(request, ProxyRequest):
        return partial(proxy, request, source, create(PROXY_FILE)), ProxyReply, 2
    keyframes = [create(KEYFRAME_FILE.format(index)) for index in range(request.max_keyframes)]
    posters = (create(THUMBNAIL_FILE), create(PREVIEW_FILE))
    chunks = [create(AUDIO_FILE.format(index)) for index in range(request.audio_chunks)]
    step = partial(analyze, request, source, keyframes, posters, chunks)
    return step, AnalysisReply, 3 + len(keyframes) + len(chunks)


def _preload() -> None:
    """Import every PyAV module and image plugin while files can still be opened."""
    for module in pkgutil.walk_packages(av.__path__, "av."):
        if module.name not in SKIPPED_MODULES:
            importlib.import_module(module.name)
    Image.init()


def main() -> int:
    """Read one request, open its files, confine this process, run the step, write one reply."""
    request = VideoRequest.model_validate_json(sys.stdin.buffer.read()).request
    _preload()
    limits = request.limits
    with ExitStack() as stack:
        source = stack.enter_context(Path(request.input_path).open("rb"))
        step, reply_type, files = _prepare(request, source, stack)
        confine(
            Limits(
                limits.memory_bytes, limits.cpu_seconds, limits.file_bytes, files + EXTRA_OPEN_FILES
            )
        )
        reply = _respond(reply_type, step)
    sys.stdout.write(reply)
    return 0


if __name__ == "__main__":
    sys.exit(main())
