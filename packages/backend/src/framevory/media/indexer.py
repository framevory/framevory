import asyncio
import hashlib
import tempfile
from decimal import Decimal
from pathlib import Path

from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from framevory.ai.errors import AiNotConfiguredError
from framevory.ai.gateway import TaskPlanner
from framevory.ai.registry import AiTask
from framevory.assets.models import Asset, AssetStatus
from framevory.common.clock import utcnow
from framevory.common.errors import DomainError
from framevory.config.schema import MediaConfig
from framevory.db.context import set_worker_context
from framevory.jobs.models import Job
from framevory.jobs.runner import LeaseKeeper, PermanentJobError
from framevory.jobs.service import JobQueue
from framevory.media.decoding import MediaDecoder
from framevory.media.duplicates import DuplicateFinder
from framevory.media.formats import DECODED_TYPES, VIDEO_MEDIA_TYPES, decoding_type
from framevory.media.jobs import AssetTarget, describe_job, version_digest
from framevory.media.models import Derivative, DerivativeKind
from framevory.media.protocol import DecodeResult, DerivativeFile, MediaError
from framevory.media.sandbox import SandboxError
from framevory.media.scratch import WORK_PREFIX
from framevory.media.video_indexing import VideoIndexer
from framevory.orgs.access import OrganizationSuspendedError, is_suspended
from framevory.quotas.errors import QuotaExceededError
from framevory.quotas.service import QuotaService
from framevory.sources.models import Source, SourceStatus
from framevory.sources.service import SourceService
from framevory.storage.managed import ManagedStore
from framevory.storage.media_types import media_type_for
from framevory.storage.ports import ObjectNotFoundError, SourceReader
from framevory.storage.sniff import SNIFF_BYTES, sniff_media_type

INACTIVE_STATUSES = (AssetStatus.MISSING, AssetStatus.DELETED)
SUSPENDED_CODE = OrganizationSuspendedError.code
DERIVATIVE_TYPE = "image/jpeg"


def _coordinate(value: float | None) -> Decimal | None:
    """Round a coordinate to the stored precision."""
    return None if value is None else Decimal(f"{value:.6f}")


def _current(asset: Asset | None, target: AssetTarget) -> Asset | None:
    """Return the asset when it still has the version and state that the job expects."""
    if asset is None or asset.status in INACTIVE_STATUSES:
        return None
    return asset if version_digest(asset.version) == target.digest else None


class AssetIndexer:
    """Decode an asset version, store its derivatives and metadata and queue its AI work."""

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        sources: SourceService,
        managed: ManagedStore,
        decoder: MediaDecoder,
        duplicates: DuplicateFinder,
        jobs: JobQueue,
        planner: TaskPlanner,
        config: MediaConfig,
        video: VideoIndexer,
        quotas: QuotaService,
    ) -> None:
        self._session_factory = session_factory
        self._sources = sources
        self._managed = managed
        self._decoder = decoder
        self._duplicates = duplicates
        self._jobs = jobs
        self._planner = planner
        self._config = config
        self._video = video
        self._quotas = quotas

    async def __call__(self, job: Job) -> None:
        """Index the asset version of a job; the last failed attempt marks the asset failed."""
        target = AssetTarget.of(job)
        if target is None:
            return
        try:
            await self._index(job, target)
        except PermanentJobError as exc:
            await self._fail(job, target, exc.code)
            raise
        except Exception as exc:
            if job.attempt >= job.max_attempts:
                await self._fail(
                    job, target, exc.code if isinstance(exc, DomainError) else "index_failed"
                )
            raise

    async def _index(self, job: Job, target: AssetTarget) -> None:
        """Download, decode and store one asset version."""
        async with self._session_factory() as db, db.begin():
            await set_worker_context(db, target.tenant_id)
            asset = _current(await db.get(Asset, target.asset_id), target)
            source = await db.get(Source, asset.source_id) if asset else None
            if asset is None or source is None or source.status == SourceStatus.PAUSED:
                return
            if await is_suspended(db, target.tenant_id):
                raise PermanentJobError(SUSPENDED_CODE)
            slug = await self._sources.org_slug(db, target.tenant_id)
            external_id, size, declared = asset.external_id, asset.size, media_type_for(asset.name)
        if size > self._config.max_file_bytes:
            raise PermanentJobError("media_too_large")
        lease = LeaseKeeper(self._session_factory, self._jobs, job.id)
        with tempfile.TemporaryDirectory(prefix=WORK_PREFIX, dir=self._config.temp_dir) as work:
            original, output = Path(work) / "original", Path(work) / "output"
            output.mkdir()
            try:
                async with self._sources.open_reader(source, slug) as reader:
                    sha256, head = await self._download(reader, external_id, original, lease)
            except ObjectNotFoundError:
                await self._set_status(target, AssetStatus.MISSING, None)
                return
            media_type = decoding_type(sniff_media_type(head), declared)
            if media_type in VIDEO_MEDIA_TYPES:
                await self._reserve(job, target, video=True)
                await self._video.index(target, original, output, sha256, media_type, str(job.id))
                return
            if media_type is None or media_type not in DECODED_TYPES:
                raise PermanentJobError("unsupported_media_type")
            await self._reserve(job, target, video=False)
            try:
                result = await self._decoder.decode(original, media_type, output)
            except (MediaError, SandboxError) as exc:
                raise PermanentJobError(exc.code) from exc
            for kind, file in self._derivatives(result):
                data = await asyncio.to_thread(self._decoder.read, output, file)
                key = self._managed.derivative_key(target.tenant_id, target.asset_id, kind)
                await self._managed.bucket.put(key, data, DERIVATIVE_TYPE)
        describe = await self._vision_configured(target)
        await self._commit(target, sha256, media_type, result, describe=describe)

    async def _reserve(self, job: Job, target: AssetTarget, *, video: bool) -> None:
        """Check the monthly video limit or count the image; over the limit the job fails."""
        async with self._session_factory() as db, db.begin():
            await set_worker_context(db, target.tenant_id)
            try:
                if video:
                    await self._quotas.check_video(db, target.tenant_id)
                else:
                    await self._quotas.reserve_image(db, target.tenant_id, str(job.id))
            except QuotaExceededError as exc:
                raise PermanentJobError(exc.code) from exc

    async def _fail(self, job: Job, target: AssetTarget, code: str) -> None:
        """Give back the image the job counted and mark the asset failed."""
        async with self._session_factory() as db, db.begin():
            await set_worker_context(db, target.tenant_id)
            await self._quotas.release_image(db, target.tenant_id, str(job.id))
        await self._set_status(target, AssetStatus.FAILED, code)

    async def _download(
        self, reader: SourceReader, external_id: str, path: Path, lease: LeaseKeeper
    ) -> tuple[bytes, bytes]:
        """Copy an original to a temporary file; return its SHA-256 and first bytes."""
        hasher = hashlib.sha256()
        head = bytearray()
        total = 0
        file = await asyncio.to_thread(path.open, "wb")
        try:
            async for chunk in reader.open_stream(external_id):
                total += len(chunk)
                if total > self._config.max_file_bytes:
                    raise PermanentJobError("media_too_large")
                hasher.update(chunk)
                if len(head) < SNIFF_BYTES:
                    head += chunk[: SNIFF_BYTES - len(head)]
                await asyncio.to_thread(file.write, chunk)
                await lease.beat()
        finally:
            await asyncio.to_thread(file.close)
        return hasher.digest(), bytes(head)

    @staticmethod
    def _derivatives(result: DecodeResult) -> tuple[tuple[DerivativeKind, DerivativeFile], ...]:
        """Pair each generated file with its kind."""
        return (DerivativeKind.THUMBNAIL, result.thumbnail), (
            DerivativeKind.PREVIEW,
            result.preview,
        )

    async def _vision_configured(self, target: AssetTarget) -> bool:
        """Tell whether a vision provider serves the organization."""
        try:
            await self._planner.plan(target.tenant_id, AiTask.VISION)
        except AiNotConfiguredError:
            return False
        return True

    async def _commit(
        self,
        target: AssetTarget,
        sha256: bytes,
        media_type: str,
        result: DecodeResult,
        *,
        describe: bool,
    ) -> None:
        """Record metadata and derivatives, refresh duplicates and queue the description."""
        async with self._session_factory() as db, db.begin():
            await set_worker_context(db, target.tenant_id)
            asset = _current(await db.get(Asset, target.asset_id, with_for_update=True), target)
            if asset is None:
                return
            asset.sha256 = sha256
            asset.media_type = media_type
            asset.width, asset.height = result.width, result.height
            asset.orientation = result.orientation
            asset.captured_at = result.captured_at
            asset.latitude = _coordinate(result.latitude)
            asset.longitude = _coordinate(result.longitude)
            asset.phash = result.phash
            asset.status = AssetStatus.READY
            asset.error_code = None
            asset.indexed_at = utcnow()
            for kind, file in self._derivatives(result):
                values = {
                    "key": self._managed.derivative_key(target.tenant_id, target.asset_id, kind),
                    "version": target.digest,
                    "media_type": DERIVATIVE_TYPE,
                    "width": file.width,
                    "height": file.height,
                    "size": file.size,
                }
                statement = insert(Derivative).values(
                    tenant_id=target.tenant_id, asset_id=target.asset_id, kind=kind, **values
                )
                await db.execute(
                    statement.on_conflict_do_update(
                        index_elements=[Derivative.tenant_id, Derivative.asset_id, Derivative.kind],
                        set_=values,
                    )
                )
            await db.flush()
            await self._duplicates.refresh(db, asset)
            if describe:
                await self._jobs.enqueue(
                    db,
                    describe_job(
                        target.tenant_id, target.asset_id, target.digest, force=target.force
                    ),
                )

    async def _set_status(self, target: AssetTarget, status: AssetStatus, code: str | None) -> None:
        """Mark the asset version of a job as failed or missing."""
        async with self._session_factory() as db, db.begin():
            await set_worker_context(db, target.tenant_id)
            asset = _current(await db.get(Asset, target.asset_id, with_for_update=True), target)
            if asset is None:
                return
            asset.status = status
            asset.error_code = code
            asset.indexed_at = utcnow()
