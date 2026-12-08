from uuid import UUID, uuid4

import pytest

from framevory.search.admin import ndcg_at, recall_at
from framevory.search.assistant import clean_citations
from framevory.search.service import fuse

A, B, C, D = (UUID(int=value) for value in range(1, 5))


def test_fusion_rewards_agreement_and_breaks_ties_by_id() -> None:
    """An asset that both retrievers rank well comes first; ties stay deterministic."""
    fused = fuse([[A, B, C], [B, D]], k=60)
    assert [asset_id for asset_id, _ in fused] == [B, A, D, C]
    assert fused[0][1] == pytest.approx(1 / 62 + 1 / 61)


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
