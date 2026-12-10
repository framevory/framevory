from collections.abc import Sequence
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from framevory.assets.models import Asset, AssetStatus
from framevory.jobs.models import ACTIVE_STATES, Job
from framevory.jobs.service import JobQueue
from framevory.media.jobs import index_job

BATCH_SIZE = 500


async def enqueue_unindexed(
    db: AsyncSession,
    jobs: JobQueue,
    tenant_id: UUID,
    *,
    source_id: UUID | None = None,
    statuses: Sequence[AssetStatus] = (AssetStatus.PENDING,),
    error_codes: Sequence[str] | None = None,
    force: bool = False,
) -> int:
    """Queue index jobs for assets in the given states that have no active job."""
    queued = 0
    after: UUID | None = None
    while True:
        statement = (
            select(Asset.id, Asset.version)
            .where(
                Asset.tenant_id == tenant_id,
                Asset.status.in_(statuses),
                Asset.media_type.is_not(None),
            )
            .order_by(Asset.id)
            .limit(BATCH_SIZE)
        )
        if source_id is not None:
            statement = statement.where(Asset.source_id == source_id)
        if error_codes is not None:
            statement = statement.where(Asset.error_code.in_(error_codes))
        if after is not None:
            statement = statement.where(Asset.id > after)
        rows = (await db.execute(statement)).all()
        if not rows:
            return queued
        requests = [
            index_job(tenant_id, asset_id, version, force=force) for asset_id, version in rows
        ]
        active = set(
            await db.scalars(
                select(Job.idempotency_key).where(
                    Job.idempotency_key.in_([request.idempotency_key for request in requests]),
                    Job.state.in_(ACTIVE_STATES),
                )
            )
        )
        for request in requests:
            if request.idempotency_key not in active:
                await jobs.enqueue(db, request)
                queued += 1
        after = rows[-1][0]
