import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass

from framevory.ai.description import ImageDescription
from framevory.ai.ports import TranscriptSegment

SENTENCE_END = re.compile(r"(?<=[.!?])\s+")
MAX_DESCRIPTION_CHARS = 4000
MAX_SENTENCE_CHARS = 300
LIST_LIMITS = {
    "objects": 100,
    "actions": 100,
    "tags": 100,
    "colors": 50,
    "visible_text": 100,
    "uncertainty": 50,
}


@dataclass(frozen=True)
class SpeechWindow:
    """Consecutive transcript text grouped into one searchable segment."""

    start_ms: int
    end_ms: int
    text: str


def clock(milliseconds: int) -> str:
    """Format a time as m:ss, or h:mm:ss for long videos."""
    seconds = max(0, milliseconds) // 1000
    hours, rest = divmod(seconds, 3600)
    minutes, seconds = divmod(rest, 60)
    return f"{hours}:{minutes:02d}:{seconds:02d}" if hours else f"{minutes}:{seconds:02d}"


def _first_sentence(text: str) -> str:
    """Return the first sentence of a paragraph, bounded."""
    return SENTENCE_END.split(text.strip(), maxsplit=1)[0][:MAX_SENTENCE_CHARS]


def _union(lists: Iterable[Sequence[str]], limit: int) -> list[str]:
    """Merge lists without case-insensitive repeats, in first-seen order."""
    seen: set[str] = set()
    merged: list[str] = []
    for values in lists:
        for value in values:
            if value.casefold() not in seen and len(merged) < limit:
                seen.add(value.casefold())
                merged.append(value)
    return merged


def merge_captions(captions: Sequence[ImageDescription]) -> ImageDescription:
    """Summarize the keyframe captions of a video into one description."""
    sentences = _union(([_first_sentence(caption.description)] for caption in captions), 1000)
    description = " ".join(sentences)[:MAX_DESCRIPTION_CHARS]
    lists = {
        field: _union((getattr(caption, field) for caption in captions), limit)
        for field, limit in LIST_LIMITS.items()
    }
    setting = next((caption.setting for caption in captions if caption.setting), None)
    return ImageDescription(
        description=description,
        setting=setting,
        language=captions[0].language,
        **lists,
    )


def speech_windows(
    segments: Iterable[TranscriptSegment], max_ms: int, max_chars: int
) -> list[SpeechWindow]:
    """Group ordered transcript segments into windows of bounded length and text."""
    windows: list[SpeechWindow] = []
    start = end = 0
    parts: list[str] = []
    for segment in segments:
        text = " ".join(segment.text.split())
        if not text:
            continue
        too_long = segment.end_ms - start > max_ms
        if parts and (too_long or len(" ".join(parts)) + len(text) + 1 > max_chars):
            windows.append(SpeechWindow(start, max(end, start + 1), " ".join(parts)[:max_chars]))
            parts = []
        if not parts:
            start, end = segment.start_ms, segment.end_ms
        parts.append(text)
        end = max(end, segment.end_ms)
    if parts:
        windows.append(SpeechWindow(start, max(end, start + 1), " ".join(parts)[:max_chars]))
    return windows
