from dataclasses import dataclass
from datetime import timedelta

import httpx
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from framevory.ai.wiring import AiServices
from framevory.audit.service import AuditLog
from framevory.config.schema import FramevoryConfig
from framevory.connectors.service import Connectors
from framevory.events.suggest import SUGGEST_KIND, EventSuggester
from framevory.exports.service import (
    EXPIRE_KIND,
    EXPORT_KIND,
    ExportExpiry,
    OrganizationExporter,
)
from framevory.jobs.maintenance import AssetPurge, UploadCleanup
from framevory.jobs.runner import JobHandler
from framevory.jobs.service import JobQueue, JobRequest
from framevory.media.cleanup import CLEANUP_KIND, DerivativeCleanup
from framevory.media.decoding import MediaDecoder
from framevory.media.describer import AssetDescriber, AssetEmbedder
from framevory.media.duplicates import DuplicateFinder
from framevory.media.indexer import AssetIndexer
from framevory.media.jobs import DESCRIBE_KIND, EMBED_KIND, INDEX_KIND, TRANSCRIBE_KIND
from framevory.media.transcriber import AssetTranscriber
from framevory.media.video import VideoProcessor
from framevory.media.video_indexing import VideoIndexer
from framevory.provisioning.purge import OrganizationPurge
from framevory.provisioning.service import PURGE_KIND
from framevory.quotas.service import QuotaService, StorageSnapshots
from framevory.search.assistant import ConversationPurge
from framevory.sources.cloud_sync import CloudSyncer
from framevory.sources.schedule import SourceScheduler
from framevory.sources.service import SourceService
from framevory.sources.sync import SourceSyncer
from framevory.storage.managed import ManagedStore
from framevory.updates.releases import CHECK_KIND, ReleaseFeed, UpdateCheck
from framevory.updates.settings import UpdateSettingsLoader
from framevory.uploads.move import MOVE_KIND, StoredUploadDelete, UploadMover
from framevory.uploads.stores import DELETE_KIND, UploadStores
from framevory.uploads.verify import UploadVerifier

MAINTENANCE_QUEUE = "maintenance"
SNAPSHOT_KIND = "usage.snapshot"


@dataclass(frozen=True)
class HandlerContext:
    """The process resources that job handlers use."""

    session_factory: async_sessionmaker[AsyncSession]
    config: FramevoryConfig
    managed: ManagedStore
    stores: UploadStores
    sources: SourceService
    jobs: JobQueue
    audit: AuditLog
    ai: AiServices
    connectors: Connectors
    quotas: QuotaService
    http: httpx.AsyncClient


def build_handlers(context: HandlerContext) -> dict[str, JobHandler]:
    """Map each job kind to the code that runs it."""
    factory, config, managed, stores, jobs = (
        context.session_factory,
        context.config,
        context.managed,
        context.stores,
        context.jobs,
    )
    profiles = config.ai.embedding_profiles()
    duplicates = DuplicateFinder(config.media.duplicate_distance)
    video = VideoIndexer(
        factory,
        managed,
        VideoProcessor(config.media),
        duplicates,
        jobs,
        context.ai.settings,
        config.media,
        context.quotas,
    )
    return {
        "upload.verify": UploadVerifier(factory, stores, jobs, context.audit),
        MOVE_KIND: UploadMover(factory, stores, jobs),
        DELETE_KIND: StoredUploadDelete(factory, stores),
        "source.sync": SourceSyncer(
            factory,
            context.sources,
            jobs,
            CloudSyncer(
                factory,
                context.connectors,
                jobs,
                timedelta(days=config.storage.full_rescan_days),
            ),
        ),
        "sources.schedule": SourceScheduler(factory, jobs, config.storage.sync_interval_minutes),
        "uploads.cleanup": UploadCleanup(factory, stores),
        "assets.purge": AssetPurge(
            factory, managed, jobs, timedelta(days=config.storage.deleted_retention_days)
        ),
        "assistant.purge": ConversationPurge(
            factory, timedelta(days=config.search.assistant.retention_days)
        ),
        SUGGEST_KIND: EventSuggester(factory, config.events),
        SNAPSHOT_KIND: StorageSnapshots(factory),
        EXPORT_KIND: OrganizationExporter(factory, managed, stores),
        EXPIRE_KIND: ExportExpiry(factory, managed),
        CHECK_KIND: UpdateCheck(
            factory,
            ReleaseFeed(context.http, config.updates),
            UpdateSettingsLoader(config.updates),
        ),
        PURGE_KIND: OrganizationPurge(factory, managed, stores, context.audit),
        CLEANUP_KIND: DerivativeCleanup(managed),
        INDEX_KIND: AssetIndexer(
            factory,
            context.sources,
            managed,
            MediaDecoder(config.media),
            duplicates,
            jobs,
            context.ai.settings,
            config.media,
            video,
            context.quotas,
        ),
        DESCRIBE_KIND: AssetDescriber(
            factory,
            managed,
            context.ai.gateway,
            jobs,
            profiles,
            config.media.description_language,
        ),
        EMBED_KIND: AssetEmbedder(factory, context.ai.gateway, profiles),
        TRANSCRIBE_KIND: AssetTranscriber(factory, managed, context.ai.gateway, jobs, profiles),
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
