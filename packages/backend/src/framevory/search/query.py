import calendar
import re
import unicodedata
from dataclasses import dataclass, field, replace
from datetime import date
from enum import StrEnum
from typing import Literal
from uuid import UUID

MAX_QUERY_CHARS = 500
YEAR = r"(?:19|20)\d{2}"
MONTHS = {
    name: number
    for number in range(1, 13)
    for name in (calendar.month_name[number].lower(), calendar.month_abbr[number].lower())
}
MONTH = "|".join(sorted(MONTHS, key=len, reverse=True))
DASHES = "-\N{EN DASH}"
LEAD = r"(?:\b(?:in|from|during|of|taken in)\s+)?"
IMAGE_WORDS = r"photos?|photographs?|pictures?|pics|images?|stills?|shots?"
VIDEO_WORDS = r"videos?|clips?|footage|movies?"
FILLER = (
    "show",
    "me",
    "find",
    "search",
    "look",
    "looking",
    "for",
    "all",
    "any",
    "some",
    "get",
    "give",
    "want",
    "need",
    "please",
)


ParsedFilter = Literal["media", "orientation", "captured"]


class MediaKind(StrEnum):
    """Broad kind of an asset."""

    IMAGE = "image"
    VIDEO = "video"


class Orientation(StrEnum):
    """Shape of a picture or video frame."""

    LANDSCAPE = "landscape"
    PORTRAIT = "portrait"
    SQUARE = "square"


@dataclass(frozen=True)
class SearchFilters:
    """Typed filters; every filter narrows the results."""

    media: MediaKind | None = None
    orientation: Orientation | None = None
    captured_from: date | None = None
    captured_to: date | None = None
    source_ids: tuple[UUID, ...] = ()
    collection_id: UUID | None = None
    event_id: UUID | None = None
    person_id: UUID | None = None
    favorites: bool = False

    def merged(self, explicit: "SearchFilters") -> "SearchFilters":
        """Return these filters with every value that the request sets replaced."""
        dates = explicit.captured_from is not None or explicit.captured_to is not None
        return SearchFilters(
            media=explicit.media or self.media,
            orientation=explicit.orientation or self.orientation,
            captured_from=explicit.captured_from if dates else self.captured_from,
            captured_to=explicit.captured_to if dates else self.captured_to,
            source_ids=explicit.source_ids or self.source_ids,
            collection_id=explicit.collection_id or self.collection_id,
            event_id=explicit.event_id or self.event_id,
            person_id=explicit.person_id or self.person_id,
            favorites=explicit.favorites or self.favorites,
        )


@dataclass(frozen=True)
class ParsedQuery:
    """Search text with the filters that were found in it."""

    text: str
    filters: SearchFilters = field(default_factory=SearchFilters)
    parsed: tuple[ParsedFilter, ...] = ()


def normalize(query: str) -> str:
    """Return the query in NFKC form with single spaces and the length limit."""
    text = unicodedata.normalize("NFKC", query)
    text = "".join(" " if unicodedata.category(char).startswith("C") else char for char in text)
    return " ".join(text.split())[:MAX_QUERY_CHARS]


def _point(prefix: str) -> str:
    """Return a pattern for a year, or a month and a year, with named groups."""
    return rf"(?:(?P<{prefix}month>{MONTH})\.?\s+)?(?P<{prefix}year>{YEAR})"


def _bounds(match: re.Match[str], prefix: str) -> tuple[date, date]:
    """Return the first and last day of a matched year or month."""
    year = int(match[f"{prefix}year"])
    month_name = match[f"{prefix}month"]
    if month_name is None:
        return date(year, 1, 1), date(year, 12, 31)
    month = MONTHS[month_name.lower()]
    return date(year, month, 1), date(year, month, calendar.monthrange(year, month)[1])


DATE_RULES: tuple[tuple[re.Pattern[str], str], ...] = (
    (
        re.compile(
            rf"\b(?:from|between)\s+{_point('a')}\s+(?:to|and|until|-)\s+{_point('b')}\b",
            re.IGNORECASE,
        ),
        "range",
    ),
    (re.compile(rf"\b{_point('a')}\s*[{DASHES}]\s*{_point('b')}\b", re.IGNORECASE), "range"),
    (re.compile(rf"\bsince\s+{_point('a')}\b", re.IGNORECASE), "since"),
    (re.compile(rf"\bbefore\s+{_point('a')}\b", re.IGNORECASE), "before"),
    (re.compile(rf"{LEAD}\b{_point('a')}\b", re.IGNORECASE), "point"),
)
ORIENTATION_RULES: tuple[re.Pattern[str], ...] = (
    re.compile(
        r"\b(?:in\s+)?(?P<value>horizontal|vertical|landscape|portrait|square)"
        r"\s+(?:orientation|format|mode|aspect)\b",
        re.IGNORECASE,
    ),
    re.compile(
        rf"\b(?P<value>horizontal|vertical)(?=\s+(?:{IMAGE_WORDS}|{VIDEO_WORDS})\b)",
        re.IGNORECASE,
    ),
)
ORIENTATIONS = {
    "horizontal": Orientation.LANDSCAPE,
    "landscape": Orientation.LANDSCAPE,
    "vertical": Orientation.PORTRAIT,
    "portrait": Orientation.PORTRAIT,
    "square": Orientation.SQUARE,
}
RATIO_NOUN = r"(?:aspect\s+ratio|ratio|format|aspect)"
RATIO_RULES: tuple[re.Pattern[str], ...] = (
    re.compile(
        rf"(?:\bin\s+)?(?<![\w:.])(?P<ratio>9[:x]16|16[:x]9|21:9)(?![\w:])(?:\s+{RATIO_NOUN}\b)?",
        re.IGNORECASE,
    ),
    re.compile(
        rf"\bin\s+(?P<ratio>2:3|3:2|3:4|4:3|4:5|5:4)(?![\w:])(?:\s+{RATIO_NOUN}\b)?",
        re.IGNORECASE,
    ),
    re.compile(
        rf"(?:\bin\s+)?(?<![\w:.])(?P<ratio>1:1|2:3|3:2|3:4|4:3|4:5|5:4)"
        rf"(?:\s+{RATIO_NOUN}\b|(?=\s+(?:{IMAGE_WORDS}|{VIDEO_WORDS})\b))",
        re.IGNORECASE,
    ),
)
IMAGE_RULE = re.compile(rf"\b(?:{IMAGE_WORDS})\b", re.IGNORECASE)
VIDEO_RULE = re.compile(rf"\b(?:{VIDEO_WORDS})\b", re.IGNORECASE)
FILLER_RULE = re.compile(rf"\b(?:{'|'.join(FILLER)})\b", re.IGNORECASE)


def _dates(text: str) -> tuple[str, date | None, date | None]:
    """Take the first date expression out of the text."""
    for rule, kind in DATE_RULES:
        match = rule.search(text)
        if match is None:
            continue
        start, end = _bounds(match, "a")
        if kind == "range":
            later_start, later_end = _bounds(match, "b")
            start, end = min(start, later_start), max(end, later_end)
        cleaned = text[: match.start()] + " " + text[match.end() :]
        if kind == "since":
            return cleaned, start, None
        if kind == "before":
            return cleaned, None, date.fromordinal(start.toordinal() - 1)
        return cleaned, start, end
    return text, None, None


def _orientation(text: str) -> tuple[str, Orientation | None]:
    """Take the first orientation or aspect ratio out of the text."""
    for rule in ORIENTATION_RULES + RATIO_RULES:
        match = rule.search(text)
        if match is None:
            continue
        cleaned = text[: match.start()] + " " + text[match.end() :]
        if rule in ORIENTATION_RULES:
            return cleaned, ORIENTATIONS[match["value"].lower()]
        width, height = (int(side) for side in re.split("[:x]", match["ratio"].lower()))
        if width == height:
            return cleaned, Orientation.SQUARE
        return cleaned, Orientation.LANDSCAPE if width > height else Orientation.PORTRAIT
    return text, None


def parse_query(query: str) -> ParsedQuery:
    """Find date, orientation and media filters in English search text."""
    text = normalize(query)
    filters = SearchFilters()
    parsed: list[ParsedFilter] = []
    text, start, end = _dates(text)
    if start is not None or end is not None:
        filters = replace(filters, captured_from=start, captured_to=end)
        parsed.append("captured")
    text, orientation = _orientation(text)
    if orientation is not None:
        filters = replace(filters, orientation=orientation)
        parsed.append("orientation")
    images, videos = IMAGE_RULE.search(text), VIDEO_RULE.search(text)
    if images and not videos:
        filters = replace(filters, media=MediaKind.IMAGE)
        parsed.append("media")
    elif videos and not images:
        filters = replace(filters, media=MediaKind.VIDEO)
        parsed.append("media")
    text = FILLER_RULE.sub(" ", VIDEO_RULE.sub(" ", IMAGE_RULE.sub(" ", text)))
    words = " ".join(text.split()).strip(" ,;:.!?")
    return ParsedQuery(words, filters, tuple(parsed))
