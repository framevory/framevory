import io
import sys
from itertools import pairwise
from pathlib import Path
from typing import BinaryIO

import av
import numpy as np
import pytest
from PIL import Image
from pydantic import ValidationError

from framevory.config.schema import MediaConfig, VideoConfig
from framevory.media.protocol import DerivativeFile, MediaError
from framevory.media.scenes import ContentDetector, Cut, PlannedSegment, plan_segments, poster_index
from framevory.media.video import VideoProcessor
from framevory.media.video_decoder import AudioChunks, parse_iso6709, proxy_size
from framevory.media.video_protocol import AUDIO_FILE, VideoAnalysis, VideoProbe
from video_files import audio_only, video

linux_only = pytest.mark.skipif(sys.platform != "linux", reason="the decoder sandbox needs Linux")


@pytest.fixture
def processor() -> VideoProcessor:
    """Return a video processor with the default limits."""
    return VideoProcessor(MediaConfig())


def write(tmp_path: Path, data: bytes, name: str = "input.mp4") -> Path:
    """Write a video and create an empty output folder."""
    (tmp_path / "output").mkdir(parents=True, exist_ok=True)
    path = tmp_path / name
    path.write_bytes(data)
    return path


async def analyze(
    processor: VideoProcessor, tmp_path: Path, data: bytes, *, audio: bool = True
) -> tuple[VideoProbe, VideoAnalysis]:
    """Probe and analyze a video in the sandbox."""
    path = write(tmp_path, data)
    probe = await processor.probe(path)
    return probe, await processor.analyze(path, probe, tmp_path / "output", audio=audio)


def test_cuts_below_the_minimum_scene_length_merge() -> None:
    """A cut too close to the previous one or to the end is dropped."""
    cuts = [Cut(1000, 40), Cut(5000, 40), Cut(5500, 90), Cut(9500, 40)]
    segments = plan_segments(
        cuts, 10_000, min_scene_ms=2000, max_keyframes=24, max_segment_ms=60_000
    )
    assert [(item.start_ms, item.end_ms) for item in segments] == [(0, 5000), (5000, 10_000)]


def test_weakest_cuts_go_when_the_budget_is_small() -> None:
    """With a budget of three keyframes only the two strongest cuts stay."""
    cuts = [Cut(3000, 30), Cut(6000, 80), Cut(9000, 50), Cut(12_000, 29)]
    segments = plan_segments(
        cuts, 15_000, min_scene_ms=1000, max_keyframes=3, max_segment_ms=60_000
    )
    assert [item.start_ms for item in segments] == [0, 6000, 9000]
    assert segments[-1].end_ms == 15_000


def test_long_scenes_split_within_the_budget() -> None:
    """A long scene gets parts with their own keyframes until the budget runs out."""
    segments = plan_segments(
        [Cut(10_000, 50)], 250_000, min_scene_ms=1000, max_keyframes=4, max_segment_ms=60_000
    )
    assert [(item.start_ms, item.end_ms) for item in segments] == [
        (0, 10_000),
        (10_000, 90_000),
        (90_000, 170_000),
        (170_000, 250_000),
    ]
    assert segments[1].keyframe_ms == 50_000
    unlimited = plan_segments(
        [], 250_000, min_scene_ms=1000, max_keyframes=24, max_segment_ms=60_000
    )
    assert len(unlimited) == 5
    assert all(item.end_ms - item.start_ms <= 60_000 for item in unlimited)


def test_poster_avoids_a_short_intro() -> None:
    """The poster comes from the longest of the first three segments."""
    segments = [PlannedSegment(0, 1000), PlannedSegment(1000, 9000), PlannedSegment(9000, 12_000)]
    assert poster_index(segments) == 1
    assert poster_index(segments[:1]) == 0


def test_content_detector_finds_a_color_change() -> None:
    """Small motion stays under the threshold and a new color passes it."""
    detector = ContentDetector(27.0, 250)
    red = np.zeros((48, 64, 3), np.int16)
    red[..., 1:] = 200
    moved = red.copy()
    moved[:8, :8] = 0
    blue = red.copy()
    blue[..., 0] = 170
    for time_ms, frame in ((0, red), (100, blue), (250, moved), (500, red), (750, blue)):
        if detector.wants(time_ms):
            detector.add(time_ms, frame)
    assert [cut.time_ms for cut in detector.cuts] == [750]


def test_locations_and_proxy_sizes() -> None:
    """ISO 6709 locations parse and proxy sides stay even inside the limit."""
    assert parse_iso6709("+40.7128-074.0060+010.000/") == (40.7128, -74.006)
    assert parse_iso6709("+91.0000+000.0000/") is None
    assert parse_iso6709("nowhere") is None
    assert proxy_size((1920, 1080), 720) == (1280, 720)
    assert proxy_size((1080, 1920), 720) == (720, 1280)
    assert proxy_size((321, 241), 720) == (320, 240)


def test_reply_cannot_point_at_other_files() -> None:
    """Keyframe and audio names must follow their series, and spans must be ordered."""
    keyframe = DerivativeFile(file="keyframe-000.jpg", width=10, height=10, size=10)
    poster = {
        "thumbnail": DerivativeFile(file="thumbnail.jpg", width=10, height=10, size=10),
        "preview": DerivativeFile(file="preview.jpg", width=10, height=10, size=10),
    }
    scene = {"start_ms": 0, "end_ms": 1000, "keyframe": keyframe}
    VideoAnalysis(duration_ms=1000, phash=0, scenes=[scene], **poster)
    bad = {**scene, "keyframe": keyframe.model_copy(update={"file": "../secret.jpg"})}
    with pytest.raises(ValidationError):
        VideoAnalysis(duration_ms=1000, phash=0, scenes=[bad], **poster)
    with pytest.raises(ValidationError):
        VideoAnalysis(duration_ms=500, phash=0, scenes=[scene], **poster)
    chunk = {"file": "audio-0001.ogg", "start_ms": 0, "end_ms": 10, "size": 1, "peak_dbfs": 0}
    with pytest.raises(ValidationError):
        VideoAnalysis(duration_ms=1000, phash=0, scenes=[scene], audio=[chunk], **poster)


def test_audio_is_written_in_chunks_with_their_peaks(tmp_path: Path) -> None:
    """Chunks follow each other without gaps and report their loudest sample."""
    files: list[BinaryIO] = [(tmp_path / AUDIO_FILE.format(i)).open("w+b") for i in range(4)]
    with av.open(io.BytesIO(video(seconds=5)), mode="r") as container:
        chunks = AudioChunks(files, 2000)
        for frame in container.decode(audio=0):
            chunks.add(frame, round(frame.time * 1000) if frame.time is not None else 0)
        outputs = chunks.close()
    for file in files:
        file.close()
    assert [chunk.file for chunk in outputs] == [AUDIO_FILE.format(i) for i in range(3)]
    assert outputs[0].start_ms == 0
    assert all(a.end_ms == b.start_ms for a, b in pairwise(outputs))
    assert 4900 <= outputs[-1].end_ms <= 5100
    assert all(-12 < chunk.peak_dbfs <= 0 for chunk in outputs)
    with av.open(str(tmp_path / outputs[0].file)) as container:
        stream = container.streams.audio[0]
        assert stream.codec_context.name == "opus"


@linux_only
async def test_probe_reads_metadata(processor: VideoProcessor, tmp_path: Path) -> None:
    """The probe gives the duration, display size, codecs and capture time."""
    data = video(metadata={"creation_time": "2024-05-01T10:00:00.000000Z"})
    probe = await processor.probe(write(tmp_path, data))
    assert 5900 <= (probe.duration_ms or 0) <= 6100
    assert (probe.width, probe.height, probe.rotation) == (320, 240, 0)
    assert (probe.video_codec, probe.audio_codec) == ("h264", "aac")
    assert probe.captured_at is not None
    assert probe.captured_at.isoformat() == "2024-05-01T10:00:00+00:00"
    assert probe.frame_rate == 25


@linux_only
async def test_location_is_kept_only_when_allowed(tmp_path: Path) -> None:
    """A recorded position is read only when the settings store locations."""
    data = video(seconds=1, metadata={"location": "+48.8584+002.2945/"})
    hidden = await VideoProcessor(MediaConfig()).probe(write(tmp_path, data))
    kept = await VideoProcessor(MediaConfig(store_location=True)).probe(write(tmp_path, data))
    assert (hidden.latitude, hidden.longitude) == (None, None)
    assert (kept.latitude, kept.longitude) == (48.8584, 2.2945)


@linux_only
async def test_spoken_video_gives_valid_timestamps(
    processor: VideoProcessor, tmp_path: Path
) -> None:
    """Scenes cut at the color change, keyframes exist and the audio is loud enough."""
    probe, analysis = await analyze(processor, tmp_path, video(seconds=8, cut_at=3))
    assert 7900 <= analysis.duration_ms <= 8200
    scenes = analysis.scenes
    assert len(scenes) == 2
    assert scenes[0].start_ms == 0
    assert abs(scenes[1].start_ms - 3000) <= 500
    assert scenes[-1].end_ms <= analysis.duration_ms
    for scene in scenes:
        with Image.open(tmp_path / "output" / scene.keyframe.file) as image:
            assert image.format == "JPEG"
            assert max(image.size) <= 768
    colors = []
    for scene in scenes:
        with Image.open(tmp_path / "output" / scene.keyframe.file) as image:
            colors.append(np.asarray(image.convert("RGB"))[5, 5])
    assert colors[0][0] > 150
    assert colors[1][2] > 150
    assert len(analysis.audio) == 1
    assert analysis.audio[0].peak_dbfs > -50
    assert probe.audio_codec == "aac"


@linux_only
async def test_silent_video_has_no_audio_chunks(processor: VideoProcessor, tmp_path: Path) -> None:
    """A video without audio gives scenes only; a silent track reports a low peak."""
    _, without = await analyze(processor, tmp_path, video(audio=None))
    assert without.audio == []
    assert without.scenes[0].start_ms == 0
    _, silent = await analyze(processor, tmp_path / "silent", video(audio="silence"))
    assert all(chunk.peak_dbfs < -50 for chunk in silent.audio)


@linux_only
async def test_rotated_video_is_upright(processor: VideoProcessor, tmp_path: Path) -> None:
    """A phone video turned by its display matrix gives portrait sizes and images."""
    probe, analysis = await analyze(
        processor, tmp_path, video(seconds=2, cut_at=None, rotation=-90)
    )
    assert (probe.width, probe.height, probe.rotation) == (240, 320, 270)
    assert analysis.preview.height > analysis.preview.width
    result = await processor.proxy(tmp_path / "input.mp4", probe, tmp_path / "output")
    assert (result.width, result.height) == (240, 320)
    with av.open(str(tmp_path / "output" / result.file)) as container:
        frame = next(container.decode(video=0))
        assert frame.rotation == -90


@linux_only
async def test_proxy_plays_with_the_original_timeline(
    processor: VideoProcessor, tmp_path: Path
) -> None:
    """The preview is H.264 with AAC, small, and as long as the original."""
    path = write(tmp_path, video(seconds=4, size=(1280, 960)))
    probe = await processor.probe(path)
    result = await processor.proxy(path, probe, tmp_path / "output")
    assert (result.width, result.height) == (960, 720)
    assert 3900 <= result.duration_ms <= 4100
    with av.open(str(tmp_path / "output" / result.file)) as container:
        assert container.streams.video[0].codec_context.name == "h264"
        assert container.streams.audio[0].codec_context.name == "aac"
        assert container.duration is not None
        assert 3.8 <= container.duration / 1_000_000 <= 4.3
    assert (tmp_path / "output" / result.file).stat().st_size == result.size


@linux_only
async def test_long_videos_are_refused(tmp_path: Path) -> None:
    """A video over the duration limit fails before it is decoded."""
    config = MediaConfig(video=VideoConfig(max_duration_seconds=10))
    with pytest.raises(MediaError) as raised:
        await VideoProcessor(config).probe(write(tmp_path, video(seconds=12, size=(64, 48))))
    assert raised.value.code == "video_too_long"


@linux_only
@pytest.mark.parametrize(
    ("name", "data"),
    [
        ("noise", bytes(range(256)) * 64),
        ("audio only", audio_only()),
        ("truncated", video(seconds=4)[:3000]),
    ],
)
async def test_damaged_videos_fail_safely(
    processor: VideoProcessor, tmp_path: Path, name: str, data: bytes
) -> None:
    """Unreadable files fail with a media error instead of stopping the worker."""
    with pytest.raises(MediaError) as raised:
        await processor.probe(write(tmp_path, data))
    assert raised.value.code == "media_corrupt", name


@linux_only
async def test_partly_written_matroska_keeps_the_readable_part(
    processor: VideoProcessor, tmp_path: Path
) -> None:
    """A cut Matroska file is indexed up to where its data ends."""
    data = video(seconds=6, cut_at=2, container="matroska", audio=None)
    probe, analysis = await analyze(processor, tmp_path, data[: len(data) * 2 // 3])
    assert probe.video_codec == "h264"
    assert 1000 <= analysis.duration_ms < 6000
    assert all(scene.end_ms <= analysis.duration_ms for scene in analysis.scenes)
