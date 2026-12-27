import hashlib
import json
from uuid import UUID

from fastapi import APIRouter
from sqlalchemy.ext.asyncio import AsyncSession

from framevory.ai.registry import AiTask
from framevory.common.errors import InvalidInputError, PermissionDeniedError
from framevory.media.service import MediaService
from framevory.orgs.access import OrgAccess, member_transaction
from framevory.search.service import SearchHit, SearchRequest, SegmentMatch
from framevory_api.deps import Db, DetachedMember, Member, ServicesDep
from framevory_api.routes.assets import asset_out, keyframe_url
from framevory_api.search_schemas import (
    SearchFeaturesOut,
    SearchFiltersBody,
    SearchHitOut,
    SearchMatchesBody,
    SearchMatchesOut,
    SearchMatchOut,
    SearchOut,
    SearchRequestBody,
    SegmentMatchOut,
)
from framevory_api.services import Services

router = APIRouter(prefix="/orgs/{org_id}/search", tags=["search"])

MAX_OFFSET = 10_000
DIGEST_CHARS = 16


def _digest(body: SearchRequestBody) -> str:
    """Return a short hash of the query and filters that a cursor belongs to."""
    data = body.model_dump(mode="json", exclude={"cursor", "limit"})
    encoded = json.dumps(data, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(encoded).hexdigest()[:DIGEST_CHARS]


def cursor_offset(body: SearchRequestBody) -> int:
    """Return the offset of a cursor after checking that it belongs to this search."""
    if body.cursor is None:
        return 0
    offset, _, digest = body.cursor.partition(".")
    if not offset.isdigit() or int(offset) > MAX_OFFSET or digest != _digest(body):
        raise InvalidInputError("The cursor belongs to another search", code="invalid_cursor")
    return int(offset)


def _segment_out(tenant_id: UUID, segment: SegmentMatch) -> SegmentMatchOut:
    """Describe a matching video moment."""
    return SegmentMatchOut(
        id=segment.id,
        kind=segment.kind,
        start_ms=segment.start_ms,
        end_ms=segment.end_ms,
        text=segment.text,
        keyframe_url=keyframe_url(tenant_id, segment.asset_id, segment.id)
        if segment.has_keyframe
        else None,
    )


def hit_out(hit: SearchHit, versions: dict[tuple[UUID, str], str]) -> SearchHitOut:
    """Describe one result with the addresses of its derivatives."""
    return SearchHitOut(
        asset_id=hit.asset.id,
        score=hit.score,
        matched_fields=list(hit.matched_fields),
        summary=hit.summary,
        segments=[_segment_out(hit.asset.tenant_id, segment) for segment in hit.segments],
        asset=asset_out(hit.asset, versions),
    )


async def _check_people_filter(
    db: AsyncSession, access: OrgAccess, services: Services, filters: SearchFiltersBody
) -> None:
    """Refuse a person filter while the organization has people tags turned off."""
    if filters.person_id is not None and not await services.people.enabled(db, access):
        raise PermissionDeniedError(
            "People tags are turned off in this organization", code="people_tags_disabled"
        )


@router.post("")
async def search(
    body: SearchRequestBody, access: Member, services: ServicesDep, db: Db
) -> SearchOut:
    """Find the assets that match a query and filters, best first."""
    await _check_people_filter(db, access, services, body.filters)
    result = await services.search.search(
        db,
        access,
        SearchRequest(
            query=body.query,
            filters=body.filters.domain(),
            parse_query=body.parse_query,
            limit=body.limit,
            offset=cursor_offset(body),
        ),
    )
    assets = [hit.asset for hit in result.hits]
    versions = await MediaService.current_derivatives(db, access.tenant_id, assets)
    more = result.next_offset is not None and result.next_offset <= MAX_OFFSET
    return SearchOut(
        hits=[hit_out(hit, versions) for hit in result.hits],
        next_cursor=f"{result.next_offset}.{_digest(body)}" if more else None,
        mode=result.mode,
        query=result.text,
        filters=SearchFiltersBody.of(result.filters),
        parsed=list(result.parsed),
    )


@router.post("/matches")
async def search_matches(
    body: SearchMatchesBody, access: DetachedMember, services: ServicesDep
) -> SearchMatchesOut:
    """Let the AI model say how well the descriptions fit a search, in percent."""
    async with member_transaction(services.session_factory, access.user_id, access.tenant_id) as (
        db,
        current,
    ):
        await _check_people_filter(db, current, services, body.filters)
    result = await services.matcher.match(
        access, SearchRequest(body.query, body.filters.domain(), parse_query=body.parse_query)
    )
    async with member_transaction(services.session_factory, access.user_id, access.tenant_id) as (
        db,
        current,
    ):
        assets = [match.hit.asset for match in result.matches]
        versions = await MediaService.current_derivatives(db, current.tenant_id, assets)
    return SearchMatchesOut(
        matches=[
            SearchMatchOut(
                hit=hit_out(match.hit, versions), percent=match.percent, reason=match.reason
            )
            for match in result.matches
        ],
        compared=result.compared,
        complete=result.complete,
    )


@router.get("/features")
async def search_features(access: Member, services: ServicesDep, db: Db) -> SearchFeaturesOut:
    """Report whether semantic search, AI matching and the assistant are available."""
    return SearchFeaturesOut(
        semantic=await services.search.semantic_available(db),
        matching=await services.matcher.available(db, access.tenant_id),
        assistant=await services.ai.gateway.available(access.tenant_id, AiTask.ASSISTANT),
    )
