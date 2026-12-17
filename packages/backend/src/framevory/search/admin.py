import math
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter
from sqlalchemy import ColumnElement, exists, func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from framevory.assets.models import Asset
from framevory.common.errors import ConflictError, NotFoundError
from framevory.config.schema import EmbeddingTaskConfig
from framevory.db.context import set_request_context, set_worker_context
from framevory.jobs.service import JobQueue
from framevory.media.jobs import embed_job
from framevory.media.models import Description, Embedding, EmbeddingProfile
from framevory.orgs.access import OrgAccess
from framevory.orgs.models import Organization, Role
from framevory.search.profiles import activate_profile, active_profile, ensure_profile
from framevory.search.service import SearchMode, SearchRequest, SearchService

TOP_K = 20
BATCH_SIZE = 500
EVALUATOR = UUID(int=0)
Sessions = async_sessionmaker[AsyncSession]


@dataclass(frozen=True)
class ProfileCoverage:
    """How many descriptions have a current vector in one profile."""

    name: str
    model: str
    dimensions: int
    active: bool
    configured: bool
    vectors: int
    descriptions: int

    @property
    def complete(self) -> bool:
        """Return whether every description has a current vector."""
        return self.vectors >= self.descriptions


class GoldQuery(BaseModel):
    """A query and the assets that a good search returns for it."""

    model_config = ConfigDict(extra="forbid")

    query: str = Field(min_length=1, max_length=500)
    relevant: list[UUID] = Field(min_length=1)


GOLD_FILE = TypeAdapter(list[GoldQuery])


@dataclass(frozen=True)
class Evaluation:
    """Mean quality of one profile over a gold file."""

    profile: str
    queries: int
    recall: float
    ndcg: float
    keyword_queries: int


def recall_at(ranked: Sequence[UUID], relevant: Sequence[UUID], k: int = TOP_K) -> float:
    """Return the share of relevant assets among the first k results."""
    return len(set(ranked[:k]) & set(relevant)) / len(set(relevant))


def ndcg_at(ranked: Sequence[UUID], relevant: Sequence[UUID], k: int = TOP_K) -> float:
    """Return the normalized discounted cumulative gain of binary relevance at k."""
    wanted = set(relevant)
    gain = sum(1 / math.log2(rank + 2) for rank, item in enumerate(ranked[:k]) if item in wanted)
    ideal = sum(1 / math.log2(rank + 2) for rank in range(min(len(wanted), k)))
    return gain / ideal


async def _tenants(sessions: Sessions) -> list[UUID]:
    """Return the id of every organization."""
    async with sessions() as db, db.begin():
        await set_request_context(db, instance_admin=True)
        return list(await db.scalars(select(Organization.id).order_by(Organization.id)))


def _current() -> ColumnElement[bool]:
    """Select whether an embedding was made from the current caption and description text."""
    text = func.concat_ws("\n", Asset.caption, Description.text)
    return Embedding.text_sha256 == func.sha256(func.convert_to(text, "UTF8"))


def _with_asset() -> ColumnElement[bool]:
    """Join a description to its asset."""
    return (Asset.tenant_id == Description.tenant_id) & (Asset.id == Description.asset_id)


async def profile_coverage(
    sessions: Sessions, configured: Sequence[EmbeddingTaskConfig]
) -> list[ProfileCoverage]:
    """Count current vectors per profile against all descriptions, over every organization."""
    async with sessions() as db, db.begin():
        await set_worker_context(db)
        profiles = list(await db.scalars(select(EmbeddingProfile).order_by(EmbeddingProfile.name)))
    vectors: Counter[UUID] = Counter()
    descriptions = 0
    for tenant_id in await _tenants(sessions):
        async with sessions() as db, db.begin():
            await set_worker_context(db, tenant_id)
            descriptions += int(
                await db.scalar(
                    select(func.count())
                    .select_from(Description)
                    .where(Description.tenant_id == tenant_id)
                )
                or 0
            )
            rows = await db.execute(
                select(Embedding.profile_id, func.count())
                .join(
                    Description,
                    (Description.tenant_id == Embedding.tenant_id)
                    & (Description.asset_id == Embedding.asset_id),
                )
                .join(Asset, _with_asset())
                .where(Embedding.tenant_id == tenant_id, _current())
                .group_by(Embedding.profile_id)
            )
            for profile_id, count in rows:
                vectors[profile_id] += count
    names = {settings.profile for settings in configured}
    stored = [
        ProfileCoverage(
            p.name, p.model, p.dimensions, p.active, p.name in names, vectors[p.id], descriptions
        )
        for p in profiles
    ]
    known = {p.name for p in profiles}
    missing = [
        ProfileCoverage(s.profile, s.model, s.dimensions, False, True, 0, descriptions)
        for s in configured
        if s.profile not in known
    ]
    return stored + missing


async def backfill(
    sessions: Sessions, jobs: JobQueue, configured: Sequence[EmbeddingTaskConfig], name: str
) -> int:
    """Queue embed jobs for every description without a current vector in a profile."""
    settings = _configured(configured, name)
    async with sessions() as db, db.begin():
        await set_worker_context(db)
        profile = await ensure_profile(db, settings, default=settings is configured[0])
    queued = 0
    for tenant_id in await _tenants(sessions):
        after: UUID | None = None
        while True:
            async with sessions() as db, db.begin():
                await set_worker_context(db, tenant_id)
                statement = (
                    select(Description.asset_id, Description.version)
                    .join(Asset, _with_asset())
                    .where(
                        Description.tenant_id == tenant_id,
                        ~exists().where(
                            Embedding.tenant_id == Description.tenant_id,
                            Embedding.asset_id == Description.asset_id,
                            Embedding.profile_id == profile.id,
                            _current(),
                        ),
                    )
                    .order_by(Description.asset_id)
                    .limit(BATCH_SIZE)
                )
                if after is not None:
                    statement = statement.where(Description.asset_id > after)
                rows = (await db.execute(statement)).all()
                for asset_id, version in rows:
                    request = embed_job(tenant_id, asset_id, version, name, force=False)
                    queued += 1 if await jobs.enqueue(db, request) else 0
            if len(rows) < BATCH_SIZE:
                break
            after = rows[-1][0]
    return queued


async def evaluate(
    sessions: Sessions,
    search: SearchService,
    org_slug: str,
    cases: Sequence[GoldQuery],
    profile: str,
) -> Evaluation:
    """Measure recall and nDCG at 20 of one profile; the evaluation sees every source."""
    async with sessions() as db, db.begin():
        await set_request_context(db, instance_admin=True)
        tenant_id = await db.scalar(select(Organization.id).where(Organization.slug == org_slug))
    if tenant_id is None:
        raise NotFoundError("No organization has this slug")
    access = OrgAccess(tenant_id, EVALUATOR, Role.ADMIN)
    recall = ndcg = 0.0
    keyword = 0
    for case in cases:
        async with sessions() as db, db.begin():
            await set_worker_context(db, tenant_id)
            result = await search.search(
                db, access, SearchRequest(case.query, limit=TOP_K, profile=profile)
            )
        ranked = [hit.asset.id for hit in result.hits]
        recall += recall_at(ranked, case.relevant)
        ndcg += ndcg_at(ranked, case.relevant)
        keyword += result.mode == SearchMode.KEYWORD
    count = max(len(cases), 1)
    return Evaluation(profile, len(cases), recall / count, ndcg / count, keyword)


async def activate(
    sessions: Sessions, configured: Sequence[EmbeddingTaskConfig], name: str, *, force: bool
) -> str | None:
    """Make a profile active and return the previous one; incomplete profiles need force."""
    _configured(configured, name)
    coverage = {item.name: item for item in await profile_coverage(sessions, configured)}
    target = coverage[name]
    if not target.complete and not force:
        raise ConflictError(
            f"The profile {name} has vectors for {target.vectors} of {target.descriptions}"
            " descriptions: run the backfill first or use --force"
        )
    async with sessions() as db, db.begin():
        await set_worker_context(db)
        previous = await active_profile(db)
        if previous is None or previous.name != name:
            await ensure_profile(db, _configured(configured, name), default=False)
            await activate_profile(db, name)
    return previous.name if previous else None


def _configured(configured: Sequence[EmbeddingTaskConfig], name: str) -> EmbeddingTaskConfig:
    """Return the configuration of a profile; vectors need a provider that can make them."""
    for settings in configured:
        if settings.profile == name:
            return settings
    raise NotFoundError(
        f"No embedding provider is configured for the profile {name}:"
        " set ai.tasks.embedding or ai.embedding_next"
    )
