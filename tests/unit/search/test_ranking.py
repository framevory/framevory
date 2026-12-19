from uuid import UUID, uuid4

import pytest

from framevory.media.models import SegmentKind
from framevory.search.admin import ndcg_at, recall_at
from framevory.search.assistant import clean_citations
from framevory.search.service import (
    SegmentMatch,
    by_best_position,
    fuse,
    hybrid_rankings,
)

A, B, C, D = (UUID(int=value) for value in range(1, 5))


def _scene(asset_id: UUID) -> SegmentMatch:
    """Return a scene match of a video."""
    return SegmentMatch(uuid4(), asset_id, SegmentKind.SCENE, 0, 5000, "A scene.", True)


def test_fusion_rewards_agreement_and_breaks_ties_by_id() -> None:
    """An asset that both retrievers rank well comes first; ties stay deterministic."""
    fused = fuse([[A, B, C], [B, D]], k=60)
    assert [asset_id for asset_id, _ in fused] == [B, A, D, C]
    assert fused[0][1] == pytest.approx(1 / 62 + 1 / 61)


def test_each_retriever_gives_an_asset_one_position() -> None:
    """Document and segment matches merge into one list; each asset keeps its best place."""
    assert by_best_position([[A, B], [B, C]], limit=10) == [A, B, C]
    assert by_best_position([[A, B], [B, C]], limit=2) == [A, B]
    assert hybrid_rankings([A], [_scene(B)], None, [], limit=10) == [[A, B]]
    spoken = [_scene(B), _scene(B), _scene(C)]
    assert hybrid_rankings([A, D], spoken, None, [], limit=10) == [[A, B, D, C]]


def test_video_scenes_add_no_extra_vote() -> None:
    """An unrelated video does not beat a better image; a closer scene still ranks its video."""
    invoice, video = A, B
    rankings = hybrid_rankings(
        [], [], [(invoice, 0.30), (video, 0.45)], [(_scene(video), 0.40)], limit=10
    )
    assert rankings == [[], [invoice, video]]
    assert [asset_id for asset_id, _ in fuse(rankings, k=60)] == [invoice, video]
    closer = hybrid_rankings(
        [], [], [(invoice, 0.30), (video, 0.45)], [(_scene(video), 0.20)], limit=10
    )
    assert closer == [[], [video, invoice]]


def test_recall_and_ndcg_use_the_first_twenty_results() -> None:
    """Metrics count relevant assets only up to the cutoff and reward early ranks."""
    ranked = [uuid4() for _ in range(25)]
    assert recall_at([A, *ranked], [A, B]) == 0.5
    assert recall_at([*ranked, A], [A]) == 0.0
    assert ndcg_at([A, B], [A, B]) == pytest.approx(1.0)
    assert ndcg_at([B, A], [A]) == pytest.approx(1 / 1.5849625007211563)


def test_citations_keep_only_allowed_assets() -> None:
    """Unknown, malformed and repeated citations are removed or merged."""
    text = f"See [asset:{A}] and [asset:{B}]  [asset:x] [asset:{str(A).upper()}]."
    cleaned, cited = clean_citations(text, {A})
    assert (cleaned, cited) == (f"See [asset:{A}] and [asset:{A}].", [A])
