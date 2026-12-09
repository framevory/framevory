from framevory.ai.description import ImageDescription
from framevory.ai.ports import TranscriptSegment
from framevory.media.transcriber import shift
from framevory.media.video_text import SpeechWindow, clock, merge_captions, speech_windows


def _caption(description: str, **lists: list[str]) -> ImageDescription:
    """Build a keyframe caption."""
    return ImageDescription(description=description, language="en", **lists)


def test_clock_formats_short_and_long_times() -> None:
    """Times show minutes and seconds, and hours only when needed."""
    assert [clock(ms) for ms in (-5, 0, 9_999, 61_000, 3_600_000, 3_725_000)] == [
        "0:00",
        "0:00",
        "0:09",
        "1:01",
        "1:00:00",
        "1:02:05",
    ]


def test_merge_captions_keeps_first_sentences_and_unique_values() -> None:
    """The video summary joins the first sentence of each scene without repeats."""
    merged = merge_captions(
        [
            _caption("A beach at dawn. Waves roll in.", tags=["Beach", "sea"], colors=["blue"]),
            _caption("A beach at dawn. Gulls fly.", tags=["beach", "sand"], colors=["Blue"]),
            _caption("A harbor! Boats are moored.", tags=["harbor"]),
        ]
    )
    assert merged.description == "A beach at dawn. A harbor!"
    assert merged.tags == ["Beach", "sea", "sand", "harbor"]
    assert merged.colors == ["blue"]
    assert merged.setting is None
    assert merged.language == "en"


def test_speech_windows_split_on_duration_and_text_size() -> None:
    """Speech groups into windows that stay inside the time and text bounds."""
    segments = [
        TranscriptSegment(0, 2_000, "One."),
        TranscriptSegment(2_000, 4_000, "  Two  words. "),
        TranscriptSegment(4_000, 4_000, "   "),
        TranscriptSegment(9_000, 11_000, "Three."),
        TranscriptSegment(11_000, 12_000, "x" * 30),
    ]
    assert speech_windows(segments, max_ms=10_000, max_chars=30) == [
        SpeechWindow(0, 4_000, "One. Two words."),
        SpeechWindow(9_000, 11_000, "Three."),
        SpeechWindow(11_000, 12_000, "x" * 30),
    ]
    assert speech_windows([TranscriptSegment(5, 5, "Hi.")], 1_000, 100) == [
        SpeechWindow(5, 6, "Hi.")
    ]


def test_shift_moves_chunk_times_onto_the_timeline() -> None:
    """Chunk-relative times move to the video timeline and stay inside the chunk."""
    chunk = {"start_ms": 600_000, "end_ms": 610_000}
    shifted = shift(
        [
            TranscriptSegment(-50, 1_000, "early"),
            TranscriptSegment(9_500, 12_000, "late"),
            TranscriptSegment(20_000, 21_000, "outside"),
            TranscriptSegment(3_000, 2_000, "reversed"),
        ],
        chunk,
    )
    assert [(item.start_ms, item.end_ms) for item in shifted] == [
        (600_000, 601_000),
        (609_500, 610_000),
        (609_999, 610_000),
        (603_000, 603_001),
    ]
