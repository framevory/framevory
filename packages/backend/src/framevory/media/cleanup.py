from collections.abc import Sequence
from itertools import batched
from uuid import UUID

from framevory.jobs.models import Job
from framevory.jobs.service import JobRequest
from framevory.media.models import DerivativeKind
from framevory.storage.managed import ManagedStore

CLEANUP_KIND = "derivatives.delete"
BATCH_SIZE = 500


def cleanup_jobs(tenant_id: UUID, source_id: UUID, asset_ids: Sequence[UUID]) -> list[JobRequest]:
    """Describe the deletion of the stored derivatives of a removed source's assets."""
    return [
        JobRequest(
            kind=CLEANUP_KIND,
            queue="maintenance",
            idempotency_key=f"{CLEANUP_KIND}:{source_id}:{index}",
            tenant_id=tenant_id,
            payload={"asset_ids": [str(asset_id) for asset_id in chunk]},
        )
        for index, chunk in enumerate(batched(asset_ids, BATCH_SIZE))
    ]


class DerivativeCleanup:
    """Delete the stored derivatives of assets whose records are gone."""

    def __init__(self, managed: ManagedStore) -> None:
        self._managed = managed

    async def __call__(self, job: Job) -> None:
        """Delete every derivative object of the listed assets."""
        if job.tenant_id is None:
            return
        for asset_id in job.payload["asset_ids"]:
            for kind in DerivativeKind:
                await self._managed.bucket.delete(
                    self._managed.derivative_key(job.tenant_id, UUID(asset_id), kind)
                )
