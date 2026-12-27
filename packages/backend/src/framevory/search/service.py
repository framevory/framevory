import array
import asyncio
import hashlib
import logging
import math
import operator
import re
from collections import defaultdict
from collections.abc import Callable, Collection, Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta
from enum import StrEnum
from functools import partial, reduce
from uuid import UUID

from redis.asyncio import Redis
from redis.exceptions import RedisError
from sqlalchemy import (
    ColumnElement,
    Float,
    Select,
    and_,
    case,
    cast,
    exists,
    func,
    literal,
    or_,
    select,
)
from sqlalchemy.dialects.postgresql import REGCONFIG
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import InstrumentedAttribute

from framevory.ai.gateway import AiGateway
from framevory.assets.access import asset_visible
from framevory.assets.models import Asset, AssetStatus, Favorite
from framevory.collections.models import CollectionAsset
from framevory.common.errors import DomainError
from framevory.config.schema import SearchConfig
from framevory.events.models import EventAsset
from framevory.media.models import (
    Description,
    Embedding,
    EmbeddingProfile,
    SegmentEmbedding,
    SegmentKind,
    VideoSegment,
)
from framevory.orgs.access import OrgAccess
from framevory.people.models import AssetPerson
from framevory.search.models import SearchDocument
from framevory.search.profiles import active_profile, named_profile
from framevory.search.query import (
    Orientation,
    ParsedFilter,
    ParsedQuery,
    SearchFilters,
    normalize,
    parse_query,
)
from framevory.search.settings import SearchSettingsLoader

logger = logging.getLogger(__name__)

type SegmentSelect = Select[UUID, UUID, str, int, int, str, bool]
type TextMatch = tuple[ColumnElement[bool], ColumnElement[float]]
type TextMatcher = Callable[[InstrumentedAttribute[str], str], TextMatch]

HIDDEN_STATUSES = (AssetStatus.DELETED, AssetStatus.MISSING)
SQUARE_TOLERANCE = 0.02
SUMMARY_CHARS = 300
EXCERPT_CHARS = 200
MAX_HIT_SEGMENTS = 3
MAX_PENDING_QUERIES = 16
MAX_PARTIAL_TERMS = 32
TEXT_CONFIG = "english"
TERM_RULE = re.compile(r'-?"[^"]*"|\S+')


class SearchMode(StrEnum):
    """How a search found its results."""

    HYBRID = "hybrid"
    KEYWORD = "keyword"
    FILTERS = "filters"


class MatchedField(StrEnum):
    """Evidence for why an asset is a result."""

    NAME = "name"
    FOLDER = "folder"
    DESCRIPTION = "description"
    SEMANTIC = "semantic"
    SCENE = "scene"
    SPEECH = "speech"


@dataclass(frozen=True)
class SearchRequest:
    """Text, explicit filters and the page to return; a profile name overrides the active one."""

    query: str
    filters: SearchFilters = field(default_factory=SearchFilters)
    parse_query: bool = True
    limit: int = 50
    offset: int = 0
    profile: str | None = None


@dataclass(frozen=True)
class SegmentMatch:
    """A scene or a stretch of speech of a video that matched a query."""

    id: UUID
    asset_id: UUID
    kind: SegmentKind
    start_ms: int
    end_ms: int
    text: str
    has_keyframe: bool


@dataclass(frozen=True)
class SearchHit:
    """One authorized result with its score, evidence and best video moments."""

    asset: Asset
    score: float
    matched_fields: tuple[MatchedField, ...]
    summary: str | None
    segments: tuple[SegmentMatch, ...] = ()


@dataclass(frozen=True)
class QueryVector:
    """The unit vector of a query and the profile it belongs to."""

    profile: EmbeddingProfile
    vector: list[float]


@dataclass(frozen=True)
class Interpretation:
    """What a search asks for: its text, its filters and the filters found in the text."""

    text: str
    filters: SearchFilters
    parsed: tuple[ParsedFilter, ...]


@dataclass(frozen=True)
class _WordMatches:
    """Assets and video segments that match by words, best first."""

    assets: list[UUID]
    fields: dict[UUID, tuple[MatchedField, ...]]
    segments: list[SegmentMatch]


@dataclass(frozen=True)
class _MeaningMatches:
    """Assets and video segments that match by vector, with their distances."""

    assets: list[tuple[UUID, float]]
    segments: list[tuple[SegmentMatch, float]]


@dataclass(frozen=True)
class SearchResult:
    """A page of results and what the search applied."""

    hits: list[SearchHit]
    next_offset: int | None
    mode: SearchMode
    text: str
    filters: SearchFilters
    parsed: tuple[ParsedFilter, ...]


def fuse(rankings: Sequence[Sequence[UUID]], k: int) -> list[tuple[UUID, float]]:
    """Combine ranked lists with reciprocal rank fusion, best first."""
    scores: dict[UUID, float] = defaultdict(float)
    for ranking in rankings:
        for position, asset_id in enumerate(ranking, start=1):
            scores[asset_id] += 1.0 / (k + position)
    return sorted(scores.items(), key=lambda item: (-item[1], str(item[0])))


def by_best_position(rankings: Sequence[Sequence[UUID]], limit: int) -> list[UUID]:
    """Merge rankings of one retriever; each asset keeps its best position, earlier lists first."""
    best: dict[UUID, tuple[int, int]] = {}
    for index, ranking in enumerate(rankings):
        for position, asset_id in enumerate(ranking):
            best[asset_id] = min(best.get(asset_id, (position, index)), (position, index))
    return sorted(best, key=lambda asset_id: best[asset_id])[:limit]


def by_best_distance(rankings: Sequence[Sequence[tuple[UUID, float]]], limit: int) -> list[UUID]:
    """Rank assets by their closest vector, of the asset itself or of one of its segments."""
    best: dict[UUID, float] = {}
    for ranking in rankings:
        for asset_id, distance in ranking:
            best[asset_id] = min(best.get(asset_id, distance), distance)
    return sorted(best, key=lambda asset_id: (best[asset_id], str(asset_id)))[:limit]


def hybrid_rankings(
    lexical: Sequence[UUID],
    spoken: Sequence[SegmentMatch],
    semantic: Sequence[tuple[UUID, float]] | None,
    similar: Sequence[tuple[SegmentMatch, float]],
    limit: int,
) -> list[list[UUID]]:
    """Return one keyword and one vector ranking, so that video segments add no extra vote."""
    videos = list(dict.fromkeys(segment.asset_id for segment in spoken))
    words = by_best_position([lexical, videos], limit)
    if semantic is None:
        return [words]
    moments = [(segment.asset_id, distance) for segment, distance in similar]
    return [words, by_best_distance([semantic, moments], limit)]


def best_segments(
    rankings: Sequence[Sequence[SegmentMatch]], k: int
) -> dict[UUID, tuple[SegmentMatch, ...]]:
    """Fuse segment rankings and keep the best few segments of each asset."""
    found = {segment.id: segment for ranking in rankings for segment in ranking}
    fused = fuse([[segment.id for segment in ranking] for ranking in rankings], k)
    grouped: dict[UUID, list[SegmentMatch]] = defaultdict(list)
    for segment_id, _ in fused:
        segment = found[segment_id]
        if len(grouped[segment.asset_id]) < MAX_HIT_SEGMENTS:
            grouped[segment.asset_id].append(segment)
    return {asset_id: tuple(segments) for asset_id, segments in grouped.items()}


def asset_date() -> ColumnElement[datetime]:
    """Return the date of an asset: capture time, else file time, else when it was added."""
    return func.coalesce(Asset.captured_at, Asset.modified_at, Asset.created_at)


def conditions(access: OrgAccess, filters: SearchFilters) -> list[ColumnElement[bool]]:
    """Return the authorization and filter conditions that every search query applies."""
    result: list[ColumnElement[bool]] = [
        Asset.tenant_id == access.tenant_id,
        asset_visible(access),
        Asset.status.not_in(HIDDEN_STATUSES),
    ]
    if filters.media is not None:
        result.append(Asset.media_type.like(f"{filters.media}/%"))
    if filters.orientation is not None:
        tolerance = func.greatest(Asset.width, Asset.height) * SQUARE_TOLERANCE
        result.append(
            {
                Orientation.LANDSCAPE: Asset.width - Asset.height > tolerance,
                Orientation.PORTRAIT: Asset.height - Asset.width > tolerance,
                Orientation.SQUARE: func.abs(Asset.width - Asset.height) <= tolerance,
            }[filters.orientation]
        )
    if filters.captured_from is not None:
        result.append(asset_date() >= _start_of(filters.captured_from))
    if filters.captured_to is not None and filters.captured_to < date.max:
        result.append(asset_date() < _start_of(filters.captured_to + timedelta(days=1)))
    if filters.source_ids:
        result.append(Asset.source_id.in_(filters.source_ids))
    if filters.collection_id is not None:
        result.append(
            exists().where(
                CollectionAsset.tenant_id == Asset.tenant_id,
                CollectionAsset.asset_id == Asset.id,
                CollectionAsset.collection_id == filters.collection_id,
            )
        )
    if filters.event_id is not None:
        result.append(
            exists().where(
                EventAsset.tenant_id == Asset.tenant_id,
                EventAsset.asset_id == Asset.id,
                EventAsset.event_id == filters.event_id,
            )
        )
    if filters.person_id is not None:
        result.append(
            exists().where(
                AssetPerson.tenant_id == Asset.tenant_id,
                AssetPerson.asset_id == Asset.id,
                AssetPerson.person_id == filters.person_id,
            )
        )
    if filters.favorites:
        result.append(
            exists().where(
                Favorite.tenant_id == Asset.tenant_id,
                Favorite.asset_id == Asset.id,
                Favorite.user_id == access.user_id,
            )
        )
    return result


def _start_of(day: date) -> datetime:
    """Return midnight UTC at the start of a day."""
    return datetime.combine(day, time.min, UTC)


def interpret(request: SearchRequest) -> Interpretation:
    """Take the filters out of the search text; filters of the request win."""
    parsed = (
        parse_query(request.query) if request.parse_query else ParsedQuery(normalize(request.query))
    )
    filters = parsed.filters.merged(request.filters)
    return Interpretation(parsed.text, filters, _parsed_names(parsed, filters))


def _parsed_names(parsed: ParsedQuery, applied: SearchFilters) -> tuple[ParsedFilter, ...]:
    """Keep the names of parsed filters that the request did not replace."""
    found = parsed.filters
    kept = {
        "media": found.media == applied.media,
        "orientation": found.orientation == applied.orientation,
        "captured": (found.captured_from, found.captured_to)
        == (applied.captured_from, applied.captured_to),
    }
    return tuple(name for name in parsed.parsed if kept[name])


def _any_words(text: str) -> str:
    """Return the words of a query joined so that any one of them matches."""
    words = [word.strip('"').lstrip("-") for word in text.split()]
    return " or ".join(word for word in words if word and word.lower() != "or")


class QueryEmbedder:
    """Embed search text with the active profile, with a short cache and a time limit.

    A call that passes the time limit keeps running, so that a slow model can finish loading
    and its vector reaches the cache; equal queries share one call.
    """

    def __init__(
        self, gateway: AiGateway, redis: Redis, config: SearchConfig, profiles: Collection[str]
    ) -> None:
        self._gateway = gateway
        self._redis = redis
        self._timeout = config.query_timeout_seconds
        self._ttl = config.query_cache_seconds
        self._profiles = frozenset(profiles)
        self._pending: dict[str, asyncio.Task[list[float] | None]] = {}

    def serves(self, profile: EmbeddingProfile) -> bool:
        """Return whether this process has a provider for the profile."""
        return profile.name in self._profiles

    async def vector(
        self, tenant_id: UUID, profile: EmbeddingProfile, text: str
    ) -> list[float] | None:
        """Return the unit vector of a query, or None when the provider cannot answer in time."""
        digest = hashlib.sha256(text.encode()).hexdigest()
        key = f"search:query:{tenant_id}:{profile.id}:{digest}"
        cached = await self._cached(key)
        if cached is not None and len(cached) == profile.dimensions:
            return cached
        task = self._pending.get(key)
        if task is None:
            if len(self._pending) >= MAX_PENDING_QUERIES:
                logger.warning("Semantic search is unavailable: busy")
                return None
            task = asyncio.create_task(self._embed(tenant_id, profile, text, key))
            self._pending[key] = task
            task.add_done_callback(partial(self._finished, key))
        try:
            return await asyncio.wait_for(asyncio.shield(task), self._timeout)
        except TimeoutError:
            logger.warning("Semantic search is unavailable: timeout")
            return None

    def _finished(self, key: str, task: asyncio.Task[list[float] | None]) -> None:
        """Forget a finished call and log a failure that no search may have seen."""
        if self._pending.get(key) is task:
            del self._pending[key]
        if not task.cancelled() and (error := task.exception()) is not None:
            logger.warning("A query embedding failed: %s", type(error).__name__)

    async def _embed(
        self, tenant_id: UUID, profile: EmbeddingProfile, text: str, key: str
    ) -> list[float] | None:
        """Ask the provider for the query vector, normalize it and cache it."""
        try:
            embedded = await self._gateway.embed(
                tenant_id, [text], purpose="search", profile=profile.name
            )
        except DomainError as exc:
            logger.warning("Semantic search is unavailable: %s", exc.code)
            return None
        values = embedded.vectors[0]
        norm = math.sqrt(sum(value * value for value in values))
        if len(values) != profile.dimensions or not norm or not math.isfinite(norm):
            return None
        vector = [value / norm for value in values]
        if self._ttl:
            try:
                await self._redis.set(key, array.array("f", vector).tobytes(), ex=self._ttl)
            except RedisError:
                logger.warning("The query cache is unavailable")
        return vector

    async def _cached(self, key: str) -> list[float] | None:
        """Read a cached query vector; a cache failure only costs a provider call."""
        try:
            data = await self._redis.get(key)
        except RedisError:
            return None
        values = array.array("f")
        if not isinstance(data, bytes) or not data or len(data) % values.itemsize:
            return None
        values.frombytes(data)
        return list(values)


class SearchService:
    """Hybrid search over the assets that a member may see."""

    def __init__(
        self, config: SearchConfig, embedder: QueryEmbedder | None, settings: SearchSettingsLoader
    ) -> None:
        self._config = config
        self._embedder = embedder
        self._settings = settings

    async def search(
        self, db: AsyncSession, access: OrgAccess, request: SearchRequest
    ) -> SearchResult:
        """Return one page of results; filters and access apply before ranking."""
        asked = interpret(request)
        text, filters = asked.text, asked.filters
        where = conditions(access, filters)
        if not text or not await self._has_terms(db, text):
            hits, more = await self._listing(
                db, access.tenant_id, where, request.offset, request.limit
            )
            next_offset = request.offset + request.limit if more else None
            return SearchResult(hits, next_offset, SearchMode.FILTERS, "", filters, asked.parsed)
        words = await self._by_words(db, where, text, _every_term)
        meaning = await self._by_meaning(db, access, where, text, request.profile)
        found = words.assets or words.segments or (meaning and (meaning.assets or meaning.segments))
        if not found and len(_terms(text)[0]) > 1:
            words = await self._by_words(db, where, text, _some_terms)
        ranked = self._ranked(words, meaning)
        page = ranked[request.offset : request.offset + request.limit]
        more = len(ranked) > request.offset + request.limit
        hits = await self._matched_hits(db, access.tenant_id, where, page, words, meaning)
        next_offset = request.offset + request.limit if more else None
        mode = SearchMode.KEYWORD if meaning is None else SearchMode.HYBRID
        return SearchResult(hits, next_offset, mode, text, filters, asked.parsed)

    async def newest(
        self, db: AsyncSession, access: OrgAccess, filters: SearchFilters, limit: int
    ) -> tuple[list[SearchHit], bool]:
        """Return the newest assets that pass the filters, and whether there are more."""
        return await self._listing(db, access.tenant_id, conditions(access, filters), 0, limit)

    async def related(
        self,
        db: AsyncSession,
        access: OrgAccess,
        filters: SearchFilters,
        text: str,
        words: Sequence[str],
        limit: int,
    ) -> list[SearchHit]:
        """Return the assets that are near to a text or hold any of its words or related words."""
        where = conditions(access, filters)
        found = await self._by_words(db, where, " ".join([text, *words]), _some_terms)
        meaning = await self._by_meaning(db, access, where, text, None)
        page = self._ranked(found, meaning)[:limit]
        return await self._matched_hits(db, access.tenant_id, where, page, found, meaning)

    async def semantic_available(self, db: AsyncSession) -> bool:
        """Return whether the search method uses vectors and the active profile has a provider."""
        if self._embedder is None or not await self._embeddings_on(db):
            return False
        profile = await active_profile(db)
        return profile is not None and self._embedder.serves(profile)

    async def _embeddings_on(self, db: AsyncSession) -> bool:
        """Return whether the search method of the instance uses vectors."""
        return (await self._settings.read(db)).method.uses_embeddings

    @staticmethod
    async def _has_terms(db: AsyncSession, text: str) -> bool:
        """Return whether the text keeps any search word after stop words are removed."""
        count = await db.scalar(
            select(func.numnode(func.websearch_to_tsquery(_text_config(), text)))
        )
        return bool(count)

    async def _by_words(
        self, db: AsyncSession, where: list[ColumnElement[bool]], text: str, matcher: TextMatcher
    ) -> _WordMatches:
        """Find assets and video segments by words, with the fields that hold them."""
        assets, fields = await self._lexical(db, where, text, matcher)
        segments = await self._segment_lexical(db, where, text, matcher)
        for segment in segments:
            kind = MatchedField.SCENE if segment.kind == SegmentKind.SCENE else MatchedField.SPEECH
            _add_field(fields, segment.asset_id, kind)
        return _WordMatches(assets, fields, segments)

    async def _by_meaning(
        self,
        db: AsyncSession,
        access: OrgAccess,
        where: list[ColumnElement[bool]],
        text: str,
        profile_name: str | None,
    ) -> _MeaningMatches | None:
        """Find assets and video segments by vector, or return None without vectors."""
        query = await self._query_vector(db, access, text, profile_name)
        if query is None:
            return None
        return _MeaningMatches(
            await self._semantic(db, where, query), await self._segment_semantic(db, where, query)
        )

    def _ranked(
        self, words: _WordMatches, meaning: _MeaningMatches | None
    ) -> list[tuple[UUID, float]]:
        """Fuse the word and the vector ranking."""
        rankings = hybrid_rankings(
            words.assets,
            words.segments,
            None if meaning is None else meaning.assets,
            () if meaning is None else meaning.segments,
            self._config.max_candidates,
        )
        return fuse(rankings, self._config.rrf_k)

    async def _matched_hits(
        self,
        db: AsyncSession,
        tenant_id: UUID,
        where: list[ColumnElement[bool]],
        page: list[tuple[UUID, float]],
        words: _WordMatches,
        meaning: _MeaningMatches | None,
    ) -> list[SearchHit]:
        """Load the assets of a page with their evidence and their best video moments."""
        fields = dict(words.fields)
        similar = [] if meaning is None else [segment for segment, _ in meaning.segments]
        near = [] if meaning is None else [asset_id for asset_id, _ in meaning.assets]
        for asset_id in [*near, *(segment.asset_id for segment in similar)]:
            _add_field(fields, asset_id, MatchedField.SEMANTIC)
        segments = best_segments([words.segments, similar], self._config.rrf_k)
        return await self._hits(db, tenant_id, where, page, fields, segments)

    async def _lexical(
        self, db: AsyncSession, where: list[ColumnElement[bool]], text: str, matcher: TextMatcher
    ) -> tuple[list[UUID], dict[UUID, tuple[MatchedField, ...]]]:
        """Rank documents that match the query text; note which fields hold any word."""
        any_query = func.websearch_to_tsquery(_text_config(), _any_words(text))
        matches, rank = matcher(SearchDocument.document, text)
        rows = await db.execute(
            select(
                Asset.id,
                SearchDocument.name.bool_op("@@")(any_query),
                SearchDocument.folder.bool_op("@@")(any_query),
                SearchDocument.content.bool_op("@@")(any_query),
            )
            .join(
                SearchDocument,
                (SearchDocument.tenant_id == Asset.tenant_id)
                & (SearchDocument.asset_id == Asset.id),
            )
            .where(*where, matches)
            .order_by(rank.desc(), Asset.id)
            .limit(self._config.max_candidates)
        )
        ranking: list[UUID] = []
        fields: dict[UUID, tuple[MatchedField, ...]] = {}
        for asset_id, in_name, in_folder, in_content in rows:
            ranking.append(asset_id)
            fields[asset_id] = tuple(
                field
                for field, matched in (
                    (MatchedField.NAME, in_name),
                    (MatchedField.FOLDER, in_folder),
                    (MatchedField.DESCRIPTION, in_content),
                )
                if matched
            )
        return ranking, fields

    async def _segment_lexical(
        self, db: AsyncSession, where: list[ColumnElement[bool]], text: str, matcher: TextMatcher
    ) -> list[SegmentMatch]:
        """Rank video segments whose text matches the query text."""
        matches, rank = matcher(VideoSegment.document, text)
        statement = _segment_select().where(*where, matches).order_by(rank.desc(), VideoSegment.id)
        return await self._segments(db, statement)

    async def _query_vector(
        self, db: AsyncSession, access: OrgAccess, text: str, profile_name: str | None
    ) -> QueryVector | None:
        """Embed the query, or return None without vectors; a named profile always applies."""
        if self._embedder is None or not (profile_name or await self._embeddings_on(db)):
            return None
        profile = await (named_profile(db, profile_name) if profile_name else active_profile(db))
        if profile is None or not self._embedder.serves(profile):
            return None
        vector = await self._embedder.vector(access.tenant_id, profile, text)
        return None if vector is None else QueryVector(profile, vector)

    async def _semantic(
        self, db: AsyncSession, where: list[ColumnElement[bool]], query: QueryVector
    ) -> list[tuple[UUID, float]]:
        """Rank assets by vector similarity and return their cosine distances."""
        distance = Embedding.vector.cosine_distance(query.vector)
        rows = await db.execute(
            select(Asset.id, distance)
            .join(
                Embedding,
                (Embedding.tenant_id == Asset.tenant_id) & (Embedding.asset_id == Asset.id),
            )
            .where(
                *where,
                Embedding.profile_id == query.profile.id,
                distance <= 1 - self._config.min_similarity,
            )
            .order_by(distance, Asset.id)
            .limit(self._config.max_candidates)
        )
        return [(asset_id, float(gap)) for asset_id, gap in rows]

    async def _segment_semantic(
        self, db: AsyncSession, where: list[ColumnElement[bool]], query: QueryVector
    ) -> list[tuple[SegmentMatch, float]]:
        """Rank video segments by vector similarity and return their cosine distances."""
        distance = SegmentEmbedding.vector.cosine_distance(query.vector)
        statement = (
            _segment_select()
            .add_columns(distance)
            .join(
                SegmentEmbedding,
                (SegmentEmbedding.tenant_id == VideoSegment.tenant_id)
                & (SegmentEmbedding.segment_id == VideoSegment.id),
            )
            .where(
                *where,
                SegmentEmbedding.profile_id == query.profile.id,
                distance <= 1 - self._config.min_similarity,
            )
            .order_by(distance, VideoSegment.id)
            .limit(self._config.max_candidates * MAX_HIT_SEGMENTS)
        )
        rows = await db.execute(statement)
        return [(_segment_match(*row[:-1]), float(row[-1])) for row in rows]

    async def _segments(self, db: AsyncSession, statement: SegmentSelect) -> list[SegmentMatch]:
        """Run a segment ranking with room for a few segments per candidate asset."""
        rows = await db.execute(statement.limit(self._config.max_candidates * MAX_HIT_SEGMENTS))
        return [_segment_match(*row) for row in rows]

    @staticmethod
    async def _listing(
        db: AsyncSession,
        tenant_id: UUID,
        where: list[ColumnElement[bool]],
        offset: int,
        limit: int,
    ) -> tuple[list[SearchHit], bool]:
        """List assets that pass the filters, newest first."""
        rows = list(
            await db.scalars(
                select(Asset)
                .where(*where)
                .order_by(asset_date().desc(), Asset.id.desc())
                .offset(offset)
                .limit(limit + 1)
            )
        )
        page = rows[:limit]
        summaries = await _summaries(db, tenant_id, [asset.id for asset in page])
        hits = [SearchHit(asset, 0.0, (), summaries.get(asset.id)) for asset in page]
        return hits, len(rows) > limit

    @staticmethod
    async def _hits(
        db: AsyncSession,
        tenant_id: UUID,
        where: list[ColumnElement[bool]],
        page: list[tuple[UUID, float]],
        fields: dict[UUID, tuple[MatchedField, ...]],
        segments: dict[UUID, tuple[SegmentMatch, ...]],
    ) -> list[SearchHit]:
        """Load the assets of a page in rank order; access is checked again."""
        ids = [asset_id for asset_id, _ in page]
        assets = {
            asset.id: asset
            for asset in await db.scalars(select(Asset).where(*where, Asset.id.in_(ids)))
        }
        summaries = await _summaries(db, tenant_id, ids)
        return [
            SearchHit(
                assets[asset_id],
                score,
                fields.get(asset_id, ()),
                summaries.get(asset_id),
                segments.get(asset_id, ()),
            )
            for asset_id, score in page
            if asset_id in assets
        ]


def _add_field(
    fields: dict[UUID, tuple[MatchedField, ...]], asset_id: UUID, matched: MatchedField
) -> None:
    """Note one more kind of evidence for an asset."""
    current = fields.get(asset_id, ())
    if matched not in current:
        fields[asset_id] = (*current, matched)


def _segment_select() -> SegmentSelect:
    """Select segment matches of the assets that the joined conditions allow."""
    return select(
        VideoSegment.id,
        VideoSegment.asset_id,
        VideoSegment.kind,
        VideoSegment.start_ms,
        VideoSegment.end_ms,
        func.left(VideoSegment.text, EXCERPT_CHARS),
        VideoSegment.keyframe_key.is_not(None),
    ).join(Asset, (Asset.tenant_id == VideoSegment.tenant_id) & (Asset.id == VideoSegment.asset_id))


def _segment_match(
    segment_id: UUID,
    asset_id: UUID,
    kind: str,
    start_ms: int,
    end_ms: int,
    excerpt: str,
    has_keyframe: bool,
) -> SegmentMatch:
    """Build a segment match from the columns of the segment select."""
    return SegmentMatch(
        segment_id, asset_id, SegmentKind(kind), start_ms, end_ms, excerpt, has_keyframe
    )


def _text_config() -> ColumnElement[str]:
    """Return the text search configuration of search documents."""
    return cast(literal(TEXT_CONFIG), REGCONFIG)


def _terms(text: str) -> tuple[list[str], list[str]]:
    """Return the words and quoted phrases that a query wants, and those that it excludes."""
    terms = list(dict.fromkeys(TERM_RULE.findall(text.lower())))
    wanted = [term for term in terms if not term.startswith("-")]
    return wanted[:MAX_PARTIAL_TERMS], [term[1:] for term in terms if term.startswith("-")]


def _every_term(document: InstrumentedAttribute[str], text: str) -> TextMatch:
    """Match documents that hold every query term, and rank them by term density."""
    query = func.websearch_to_tsquery(_text_config(), text)
    return document.bool_op("@@")(query), func.ts_rank_cd(document, query)


def _some_terms(document: InstrumentedAttribute[str], text: str) -> TextMatch:
    """Match documents that hold any query term; terms that few documents hold weigh more."""
    wanted, excluded = (
        [document.bool_op("@@")(func.websearch_to_tsquery(_text_config(), term)) for term in terms]
        for terms in _terms(text)
    )
    total = cast(func.count().over(), Float)
    weights = [
        case((holds, func.ln(1 + total / func.count().filter(holds).over())), else_=0.0)
        for holds in wanted
    ]
    return and_(or_(*wanted), *(~holds for holds in excluded)), reduce(operator.add, weights)


async def _summaries(db: AsyncSession, tenant_id: UUID, ids: Sequence[UUID]) -> dict[UUID, str]:
    """Return the start of the human caption, else of the AI description, of each asset."""
    if not ids:
        return {}
    rows = await db.execute(
        select(Asset.id, func.coalesce(Asset.caption, Description.data["description"].astext))
        .outerjoin(
            Description,
            (Description.tenant_id == Asset.tenant_id) & (Description.asset_id == Asset.id),
        )
        .where(Asset.tenant_id == tenant_id, Asset.id.in_(ids))
    )
    return {asset_id: text[:SUMMARY_CHARS] for asset_id, text in rows if text}
