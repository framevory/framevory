from datetime import timedelta

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from framevory.audit.service import AuditLog
from framevory.config.schema import StorageConfig
from framevory.jobs.maintenance import AssetPurge, UploadCleanup
from framevory.jobs.runner import JobHandler
from framevory.jobs.service import JobQueue, JobRequest
from framevory.sources.service import SourceService
from framevory.sources.sync import SourceSyncer
from framevory.storage.managed import ManagedStore
from framevory.uploads.verify import UploadVerifier

MAINTENANCE_QUEUE = "maintenance"


def build_handlers(
    session_factory: async_sessionmaker[AsyncSession],
    config: StorageConfig,
    managed: ManagedStore,
    sources: SourceService,
    jobs: JobQueue,
    audit: AuditLog,
) -> dict[str, JobHandler]:
    """Map each job kind to the code that runs it."""
    return {
        "upload.verify": UploadVerifier(session_factory, managed, jobs, audit),
        "source.sync": SourceSyncer(session_factory, sources, jobs),
        "uploads.cleanup": UploadCleanup(session_factory, managed),
        "assets.purge": AssetPurge(
            session_factory, managed, timedelta(days=config.deleted_retention_days)
        ),
    }


def maintenance_job(kind: str) -> JobRequest:
    """Describe a recurring instance-wide maintenance job."""
    return JobRequest(
        kind=kind,
        queue=MAINTENANCE_QUEUE,
        idempotency_key=f"maintenance:{kind}",
        tenant_id=None,
        max_attempts=3,
    )
