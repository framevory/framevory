import math
from dataclasses import dataclass
from itertools import pairwise

import numpy as np
import numpy.typing as npt


@dataclass(frozen=True)
class Cut:
    """A detected scene change and how strong it is."""

    time_ms: int
    score: float


@dataclass(frozen=True)
class PlannedSegment:
    """A scene or part of a scene that gets one keyframe at its middle."""

    start_ms: int
    end_ms: int

    @property
    def keyframe_ms(self) -> int:
        """Return the time of the keyframe."""
        return (self.start_ms + self.end_ms) // 2


class ContentDetector:
    """Find cuts where the mean HSV difference between sampled frames passes a threshold."""

    def __init__(self, threshold: float, step_ms: int) -> None:
        self._threshold = threshold
        self._step_ms = step_ms
        self._next_ms: int | None = None
        self._previous: npt.NDArray[np.int16] | None = None
        self.cuts: list[Cut] = []

    def wants(self, time_ms: int) -> bool:
        """Tell whether the frame at this time is the next sample."""
        return self._next_ms is None or time_ms >= self._next_ms

    def add(self, time_ms: int, hsv: npt.NDArray[np.int16]) -> None:
        """Compare a sampled frame with the previous sample."""
        self._next_ms = time_ms + self._step_ms
        if self._previous is not None and self._previous.shape == hsv.shape:
            score = float(np.abs(hsv - self._previous).mean())
            if score >= self._threshold:
                self.cuts.append(Cut(time_ms, score))
        self._previous = hsv


def _strong_cuts(
    cuts: list[Cut], duration_ms: int, min_scene_ms: int, max_scenes: int
) -> list[Cut]:
    """Drop cuts that make too short scenes, then keep only the strongest ones."""
    kept: list[Cut] = []
    for cut in sorted(cuts, key=lambda item: item.time_ms):
        start = kept[-1].time_ms if kept else 0
        if cut.time_ms - start >= min_scene_ms and duration_ms - cut.time_ms >= min_scene_ms:
            kept.append(cut)
    strongest = sorted(kept, key=lambda item: item.score, reverse=True)[: max_scenes - 1]
    return sorted(strongest, key=lambda item: item.time_ms)


def _allocate(lengths: list[int], max_segment_ms: int, budget: int) -> list[int]:
    """Give each scene one keyframe and the rest to the scenes with the longest parts."""
    wanted = [max(1, math.ceil(length / max_segment_ms)) for length in lengths]
    parts = [1] * len(lengths)
    for _ in range(budget - len(lengths)):
        open_scenes = [index for index in range(len(lengths)) if parts[index] < wanted[index]]
        if not open_scenes:
            break
        chosen = max(open_scenes, key=lambda index: lengths[index] / parts[index])
        parts[chosen] += 1
    return parts


def plan_segments(
    cuts: list[Cut],
    duration_ms: int,
    *,
    min_scene_ms: int,
    max_keyframes: int,
    max_segment_ms: int,
) -> list[PlannedSegment]:
    """Turn cuts into ordered segments with one keyframe each, within the keyframe budget."""
    duration_ms = max(duration_ms, 1)
    kept = _strong_cuts(cuts, duration_ms, min_scene_ms, max_keyframes)
    bounds = [0, *(cut.time_ms for cut in kept), duration_ms]
    scenes = list(pairwise(bounds))
    parts = _allocate([end - start for start, end in scenes], max_segment_ms, max_keyframes)
    segments: list[PlannedSegment] = []
    for (start, end), count in zip(scenes, parts, strict=True):
        edges = [start + (end - start) * index // count for index in range(count + 1)]
        segments.extend(PlannedSegment(first, last) for first, last in pairwise(edges))
    return segments


def poster_index(segments: list[PlannedSegment]) -> int:
    """Choose the longest of the first three segments, which avoids short intros."""
    first = segments[:3]
    return max(range(len(first)), key=lambda index: first[index].end_ms - first[index].start_ms)
