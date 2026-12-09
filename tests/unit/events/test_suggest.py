from datetime import UTC, datetime, timedelta
from uuid import UUID

from framevory.events.suggest import Candidate, folder_of, group_candidates

SOURCE = UUID(int=1)
OTHER = UUID(int=2)
GAP = timedelta(hours=8)


def _at(day: int, hour: int) -> datetime:
    """Return a capture time in March 2024."""
    return datetime(2024, 3, day, hour, tzinfo=UTC)


def _candidate(
    number: int, when: datetime, folder: str | None = None, source: UUID = SOURCE
) -> Candidate:
    """Return a candidate asset."""
    return Candidate(UUID(int=100 + number), source, folder, when)


def test_close_captures_form_one_group_and_gaps_split_them() -> None:
    """A gap longer than the limit starts a new group; small groups are not suggested."""
    candidates = [
        _candidate(1, _at(5, 10)),
        _candidate(2, _at(5, 12)),
        _candidate(3, _at(5, 19)),
        _candidate(4, _at(7, 9)),
        _candidate(5, _at(7, 10)),
    ]
    groups = group_candidates(list(reversed(candidates)), GAP, 3)
    assert [(group.name, len(group.asset_ids)) for group in groups] == [("2024-03-05", 3)]
    assert (groups[0].starts_at, groups[0].ends_at) == (_at(5, 10), _at(5, 19))


def test_folders_and_sources_never_share_a_group() -> None:
    """Assets of other folders or sources are grouped apart and named after their folder."""
    candidates = [
        _candidate(1, _at(5, 10), "fairs/Berlin 2024"),
        _candidate(2, _at(5, 11), "fairs/Berlin 2024"),
        _candidate(3, _at(5, 10), "office"),
        _candidate(4, _at(5, 11), "office"),
        _candidate(5, _at(5, 12), "fairs/Berlin 2024", OTHER),
    ]
    groups = group_candidates(candidates, GAP, 2)
    assert sorted(group.name for group in groups) == ["Berlin 2024", "office"]


def test_a_group_spanning_days_is_named_by_its_range() -> None:
    """Captures that continue past midnight keep one group with a date range name."""
    candidates = [_candidate(1, _at(5, 22)), _candidate(2, _at(6, 2)), _candidate(3, _at(6, 5))]
    assert [group.name for group in group_candidates(candidates, GAP, 3)] == [
        "2024-03-05 to 2024-03-06"
    ]


def test_the_fingerprint_depends_only_on_the_members() -> None:
    """The same assets in any order give the same fingerprint; another set does not."""
    first = group_candidates([_candidate(n, _at(5, 10 + n)) for n in range(3)], GAP, 3)[0]
    second = group_candidates([_candidate(n, _at(5, 10 + n)) for n in (2, 0, 1)], GAP, 3)[0]
    third = group_candidates([_candidate(n, _at(5, 10 + n)) for n in range(4)], GAP, 3)[0]
    assert first.fingerprint == second.fingerprint != third.fingerprint


def test_uploads_have_no_folder() -> None:
    """Only external sources have folders."""
    assert folder_of("uploads/123", "managed") is None
    assert folder_of("fairs/Berlin/IMG_1.jpg", "local") == "fairs/Berlin"
    assert folder_of("IMG_1.jpg", "s3") is None
