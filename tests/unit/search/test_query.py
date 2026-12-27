from datetime import date

import pytest

from framevory.assets.filters import AssetFilters, MediaKind, Orientation
from framevory.search.query import MAX_QUERY_CHARS, normalize, parse_query


def test_user_story_query() -> None:
    """Orientation, media and year leave only the subject words."""
    parsed = parse_query("horizontal photos of our trade fair in 2024")
    assert parsed.filters == AssetFilters(
        media=MediaKind.IMAGE,
        orientation=Orientation.LANDSCAPE,
        captured_from=date(2024, 1, 1),
        captured_to=date(2024, 12, 31),
    )
    assert parsed.text == "of our trade fair"
    assert set(parsed.parsed) == {"media", "orientation", "captured"}


@pytest.mark.parametrize(
    ("query", "start", "end"),
    [
        ("beach in March 2023", date(2023, 3, 1), date(2023, 3, 31)),
        ("beach feb 2024", date(2024, 2, 1), date(2024, 2, 29)),
        ("from 2020 to 2022 beach", date(2020, 1, 1), date(2022, 12, 31)),
        ("between May 2021 and June 2021", date(2021, 5, 1), date(2021, 6, 30)),
        ("beach 2019-2021", date(2019, 1, 1), date(2021, 12, 31)),
        ("since 2022 beach", date(2022, 1, 1), None),
        ("before 2020 beach", None, date(2019, 12, 31)),
    ],
)
def test_date_expressions(query: str, start: date | None, end: date | None) -> None:
    """Years, months and ranges become inclusive date bounds."""
    filters = parse_query(query).filters
    assert (filters.captured_from, filters.captured_to) == (start, end)


@pytest.mark.parametrize(
    "query",
    ["landscape photos of mountains", "portrait of the director", "the main square", "IMG_2024"],
)
def test_subjects_are_not_filters(query: str) -> None:
    """Landscape and portrait subjects, places and file names stay search words."""
    parsed = parse_query(query)
    assert parsed.filters.orientation is None
    assert parsed.filters.captured_from is None


def test_orientation_phrases() -> None:
    """Explicit orientation phrases are filters."""
    assert parse_query("team in portrait orientation").filters.orientation == Orientation.PORTRAIT
    assert parse_query("square format logo").filters.orientation == Orientation.SQUARE
    assert parse_query("vertical videos of the stand").filters == AssetFilters(
        media=MediaKind.VIDEO, orientation=Orientation.PORTRAIT
    )


@pytest.mark.parametrize(
    ("query", "orientation", "text"),
    [
        ("cover image in 9:16 about mites", Orientation.PORTRAIT, "cover about mites"),
        ("16x9 banner", Orientation.LANDSCAPE, "banner"),
        ("logo in 1:1 format", Orientation.SQUARE, "logo"),
        ("4:3 photos of the stand", Orientation.LANDSCAPE, "of the stand"),
        ("story 4:5 aspect ratio", Orientation.PORTRAIT, "story"),
        ("cover in 4:5 about mites", Orientation.PORTRAIT, "cover about mites"),
    ],
)
def test_aspect_ratios(query: str, orientation: Orientation, text: str) -> None:
    """An aspect ratio is an orientation filter and not a search word."""
    parsed = parse_query(query)
    assert (parsed.filters.orientation, parsed.text) == (orientation, text)


@pytest.mark.parametrize(
    "query", ["1:1 meeting", "3:2 victory", "train at 19:16", "clock at 9:16:30", "ref A16:9"]
)
def test_other_numbers_are_not_aspect_ratios(query: str) -> None:
    """Scores, times and references stay search words."""
    parsed = parse_query(query)
    assert (parsed.filters.orientation, parsed.text) == (None, query)


def test_mixed_media_words_set_no_media_filter() -> None:
    """A query that names photos and videos keeps both kinds."""
    parsed = parse_query("photos and videos of the launch")
    assert parsed.filters.media is None
    assert parsed.text == "and of the launch"


def test_filler_words_are_removed() -> None:
    """Commands such as show me or find do not become required words."""
    assert parse_query("Show me all pictures of the beach, please").text == "of the beach"


def test_explicit_filters_win() -> None:
    """Request filters replace the ones found in the text."""
    parsed = parse_query("videos from 2024").filters
    explicit = AssetFilters(media=MediaKind.IMAGE, captured_to=date(2023, 6, 30))
    merged = parsed.merged(explicit)
    assert merged.media == MediaKind.IMAGE
    assert (merged.captured_from, merged.captured_to) == (None, date(2023, 6, 30))


def test_normalize_limits_and_cleans_text() -> None:
    """Control characters go, width variants fold and the length is capped."""
    assert normalize(chr(0xFF42) + "each\x00  sunset\n") == "beach sunset"
    assert len(normalize("a" * (MAX_QUERY_CHARS + 50))) == MAX_QUERY_CHARS
