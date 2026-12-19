import io
import math
from typing import Literal

import av
import numpy as np
from av.audio.frame import AudioFrame
from av.video.frame import VideoFrame

AUDIO_RATE = 48_000
FIRST_COLOR = (200, 30, 30)
SECOND_COLOR = (30, 60, 200)


def _frame(index: int, fps: int, size: tuple[int, int], cut_at: float | None) -> VideoFrame:
    """Draw a flat color with a small moving square; the color changes at the cut."""
    width, height = size
    image = np.zeros((height, width, 3), np.uint8)
    after_cut = cut_at is not None and index / fps >= cut_at
    image[:] = SECOND_COLOR if after_cut else FIRST_COLOR
    left = (index * 2) % max(1, width - 20)
    image[height // 3 : height // 3 + 16, left : left + 16] = 255
    return VideoFrame.from_ndarray(image, format="rgb24")


def _audio(seconds: float, kind: Literal["tone", "silence"]) -> list[AudioFrame]:
    """Return mono frames of a 440 Hz tone or of digital silence."""
    samples = int(seconds * AUDIO_RATE)
    times = np.arange(samples) / AUDIO_RATE
    amplitude = 0.3 if kind == "tone" else 0.0
    signal = (amplitude * np.sin(2 * math.pi * 440 * times)).astype(np.float32)
    frames = []
    for start in range(0, samples, 1024):
        frame = AudioFrame.from_ndarray(
            signal[start : start + 1024].reshape(1, -1), format="flt", layout="mono"
        )
        frame.sample_rate = AUDIO_RATE
        frames.append(frame)
    return frames


def video(
    *,
    seconds: float = 6.0,
    cut_at: float | None = 3.0,
    fps: int = 25,
    size: tuple[int, int] = (320, 240),
    audio: Literal["tone", "silence"] | None = "tone",
    rotation: int = 0,
    container: str = "mp4",
    metadata: dict[str, str] | None = None,
) -> bytes:
    """Encode a small H.264 video with an optional AAC track and one hard cut."""
    buffer = io.BytesIO()
    with av.open(buffer, mode="w", format=container) as output:
        for key, value in (metadata or {}).items():
            output.metadata[key] = value
        stream = output.add_stream("libx264", rate=fps)
        codec = stream.codec_context
        codec.width, codec.height, codec.pix_fmt = size[0], size[1], "yuv420p"
        codec.options = {"preset": "ultrafast"}
        if rotation:
            stream.set_display_rotation(rotation)
        sound = output.add_stream("aac", rate=AUDIO_RATE, layout="mono") if audio else None
        for index in range(round(seconds * fps)):
            for packet in stream.encode(_frame(index, fps, size, cut_at)):
                output.mux(packet)
        for packet in stream.encode(None):
            output.mux(packet)
        if sound is not None and audio is not None:
            for frame in _audio(seconds, audio):
                for audio_packet in sound.encode(frame):
                    output.mux(audio_packet)
            for audio_packet in sound.encode(None):
                output.mux(audio_packet)
    return buffer.getvalue()


def audio_only(seconds: float = 2.0) -> bytes:
    """Encode an MP4 file that has only an audio track."""
    buffer = io.BytesIO()
    with av.open(buffer, mode="w", format="mp4") as output:
        sound = output.add_stream("aac", rate=AUDIO_RATE, layout="mono")
        for frame in _audio(seconds, "tone"):
            for packet in sound.encode(frame):
                output.mux(packet)
        for packet in sound.encode(None):
            output.mux(packet)
    return buffer.getvalue()
