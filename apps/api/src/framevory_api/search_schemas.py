from datetime import date, datetime
from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import Field, StringConstraints, model_validator

from framevory.ai.instance import Origin
from framevory.media.models import SegmentKind
from framevory.search.methods import MAX_COMPARED_FILES, MIN_COMPARED_FILES, SearchMethod
from framevory.search.query import MediaKind, Orientation, ParsedFilter, SearchFilters
from framevory.search.service import MatchedField, SearchMode
from framevory_api.schemas import ApiModel
from framevory_api.storage_schemas import AssetOut

MAX_QUERY_LENGTH = 500
MAX_MESSAGE_LENGTH = 2000


class SearchFiltersBody(ApiModel):
    """Filters that narrow a search; dates are inclusive UTC days."""

    media: MediaKind | None = None
    orientation: Orientation | None = None
    captured_from: date | None = None
    captured_to: date | None = None
    source_ids: list[UUID] = Field(default_factory=list, max_length=100)
    collection_id: UUID | None = None
    event_id: UUID | None = None
    person_id: UUID | None = None
    favorites: bool = False

    @model_validator(mode="after")
    def _check_dates(self) -> Self:
        """Refuse a date range that ends before it starts."""
        if self.captured_from and self.captured_to and self.captured_from > self.captured_to:
            raise ValueError("captured_from must not be after captured_to")
        return self

    def domain(self) -> SearchFilters:
        """Return the filters as the search service takes them."""
        return SearchFilters(
            media=self.media,
            orientation=self.orientation,
            captured_from=self.captured_from,
            captured_to=self.captured_to,
            source_ids=tuple(self.source_ids),
            collection_id=self.collection_id,
            event_id=self.event_id,
            person_id=self.person_id,
            favorites=self.favorites,
        )

    @classmethod
    def of(cls, filters: SearchFilters) -> "SearchFiltersBody":
        """Describe the filters that a search applied."""
        return cls(
            media=filters.media,
            orientation=filters.orientation,
            captured_from=filters.captured_from,
            captured_to=filters.captured_to,
            source_ids=list(filters.source_ids),
            collection_id=filters.collection_id,
            event_id=filters.event_id,
            person_id=filters.person_id,
            favorites=filters.favorites,
        )


class SearchRequestBody(ApiModel):
    """Search text, explicit filters and the page to return."""

    query: str = Field(default="", max_length=MAX_QUERY_LENGTH)
    filters: SearchFiltersBody = Field(default_factory=SearchFiltersBody)
    parse_query: bool = True
    limit: int = Field(default=50, ge=1, le=100)
    cursor: str | None = Field(default=None, max_length=64)


class SegmentMatchOut(ApiModel):
    """A moment of a video that matched; the text is a plain-text excerpt."""

    id: UUID
    kind: SegmentKind
    start_ms: int
    end_ms: int
    text: str
    keyframe_url: str | None


class SearchHitOut(ApiModel):
    """One result with the evidence for why it matched and its best video moments."""

    asset_id: UUID
    score: float
    matched_fields: list[MatchedField]
    summary: str | None
    segments: list[SegmentMatchOut]
    asset: AssetOut


class SearchOut(ApiModel):
    """A page of results and what the search applied."""

    hits: list[SearchHitOut]
    next_cursor: str | None
    mode: SearchMode
    query: str
    filters: SearchFiltersBody
    parsed: list[ParsedFilter]


class SearchMatchesBody(ApiModel):
    """Search text and explicit filters to compare with the descriptions."""

    query: str = Field(min_length=1, max_length=MAX_QUERY_LENGTH)
    filters: SearchFiltersBody = Field(default_factory=SearchFiltersBody)
    parse_query: bool = True


class SearchMatchOut(ApiModel):
    """A result with the percentage and the plain-text reason that the AI model gave."""

    hit: SearchHitOut
    percent: int
    reason: str


class SearchMatchesOut(ApiModel):
    """The matches, best first; complete is true when the AI model compared every asset."""

    matches: list[SearchMatchOut]
    compared: list[UUID]
    complete: bool


class SearchFeaturesOut(ApiModel):
    """Which search features the organization can use now."""

    semantic: bool
    matching: bool
    assistant: bool


class SearchSettingsIn(ApiModel):
    """The search method and how many files the AI model compares for one search."""

    method: SearchMethod
    compared_files: int = Field(ge=MIN_COMPARED_FILES, le=MAX_COMPARED_FILES)


class SearchSettingsOut(ApiModel):
    """The search settings of the instance and what decides whether they fit."""

    editable: bool
    origin: Origin
    method: SearchMethod
    compared_files: int
    embeddings_ready: bool
    ai_ready: bool
    largest_library: int


class AssistantRequestBody(ApiModel):
    """A question, optionally in an existing conversation."""

    conversation_id: UUID | None = None
    message: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_MESSAGE_LENGTH)
    ]


class AssistantOut(ApiModel):
    """The answer with the assets it cites and the results of the last search."""

    conversation_id: UUID
    answer: str
    assets: list[AssetOut]
    results: list[SearchHitOut]


class ConversationTurnOut(ApiModel):
    """A question or an answer of a conversation."""

    id: UUID
    role: Literal["user", "assistant"]
    content: str
    assets: list[AssetOut]
    created_at: datetime


class ConversationOut(ApiModel):
    """The questions and answers of an own conversation."""

    id: UUID
    turns: list[ConversationTurnOut]
