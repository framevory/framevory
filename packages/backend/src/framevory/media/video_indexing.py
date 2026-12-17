import asyncio
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Any

from sqlalchemy import delete
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from framevory.ai.errors import AiNotConfiguredError
from framevory.ai.gateway import TaskPlanner
from framevory.ai.registry import AiTask
from framevory.assets.models import Asset, AssetStatus
from framevory.common.clock import utcnow
from framevory.config.schema import MediaConfig
from framevory.db.context import set_worker_context
from framevory.jobs.runner import PermanentJobError
from framevory.jobs.service import JobQueue
from framevory.media.decoding import MediaDecoder, open_output
from framevory.media.duplicates import DuplicateFinder
from framevory.media.jobs import AssetTarget, describe_job, transcribe_job, version_digest
from framevory.media.models import (
    Derivative,
    DerivativeKind,
    SegmentKind,
    TranscriptStatus,
    Video,
    VideoSegment,
)
from framevory.media.protocol import DerivativeFile, MediaError
from framevory.media.sandbox import SandboxError
from framevory.media.video import VideoProcessor
from framevory.media.video_protocol import ProxyResult, VideoAnalysis, VideoProbe
from framevory.quotas.models import UsageKind
from framevory.quotas.service import QuotaService
from framevory.storage.managed import ManagedStore

IMAGE_TYPE = "image/jpeg"
PROXY_TYPE = "video/mp4"
AUDIO_TYPE = "audio/ogg"


def _coordinate(value: float | None) -> Decimal | None:
    """Round a coordinate to the stored precision."""
    return None if value is None else Decimal(f"{value:.6f}")


@dataclass(frozen=True)
class StoredVideo:
    """What the indexer stored for one video version."""

    probe: VideoProbe
    analysis: VideoAnalysis
    proxy: ProxyResult | None
    proxy_error: str | None
    keyframes: list[str]
    audio: list[dict[str, Any]]
    transcript: TranscriptStatus

    def keys(self, managed: ManagedStore, target: AssetTarget) -> set[str]:
        """Return every object key that belongs to this version."""
        kinds = [DerivativeKind.THUMBNAIL, DerivativeKind.PREVIEW]
        if self.proxy is not None:
            kinds.append(DerivativeKind.PROXY)
        posters = {
            managed.derivative_key(target.tenant_id, target.asset_id, kind) for kind in kinds
        }
        return posters | set(self.keyframes) | {chunk["key"] for chunk in self.audio}


class VideoIndexer:
    """Analyze a downloaded video, store its keyframes, poster, proxy and audio, record it."""

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        managed: ManagedStore,
        processor: VideoProcessor,
        duplicates: DuplicateFinder,
        jobs: JobQueue,
        planner: TaskPlanner,
        config: MediaConfig,
        quotas: QuotaService,
    ) -> None:
        self._session_factory = session_factory
        self._managed = managed
        self._processor = processor
        self._duplicates = duplicates
        self._jobs = jobs
        self._planner = planner
        self._config = config
        self._quotas = quotas

    async def index(
        self,
        target: AssetTarget,
        original: Path,
        output: Path,
        sha256: bytes,
        media_type: str,
        usage_key: str,
    ) -> None:
        """Process one video version, commit it and meter its length under the usage key."""
        try:
            probe = await self._processor.probe(original)
            transcribe = probe.audio_codec is not None and await self._configured(
                target, AiTask.TRANSCRIPTION
            )
            analysis = await self._processor.analyze(original, probe, output, audio=transcribe)
        except (MediaError, SandboxError) as exc:
            raise PermanentJobError(exc.code) from exc
        proxy, proxy_error = await self._proxy(original, probe, output)
        stored = await self._store(target, output, probe, analysis, proxy, proxy_error, transcribe)
        describe = await self._configured(target, AiTask.VISION)
        if await self._commit(target, sha256, media_type, stored, usage_key, describe=describe):
            await self._managed.delete_derivatives(
                target.tenant_id, target.asset_id, keep=stored.keys(self._managed, target)
            )

    async def _configured(self, target: AssetTarget, task: AiTask) -> bool:
        """Tell whether a provider serves a task for the organization."""
        try:
            await self._planner.plan(target.tenant_id, task)
        except AiNotConfiguredError:
            return False
        return True

    async def _proxy(
        self, original: Path, probe: VideoProbe, output: Path
    ) -> tuple[ProxyResult | None, str | None]:
        """Encode the preview video; a failure leaves the video without one."""
        if not self._config.video.proxy:
            return None, None
        try:
            return await self._processor.proxy(original, probe, output), None
        except (MediaError, SandboxError) as exc:
            return None, exc.code

    async def _put(self, output: Path, file: DerivativeFile, key: str) -> None:
        """Upload one generated image."""
        data = await asyncio.to_thread(MediaDecoder.read, output, file)
        await self._managed.bucket.put(key, data, IMAGE_TYPE)

    async def _store(
        self,
        target: AssetTarget,
        output: Path,
        probe: VideoProbe,
        analysis: VideoAnalysis,
        proxy: ProxyResult | None,
        proxy_error: str | None,
        transcribe: bool,
    ) -> StoredVideo:
        """Upload the poster, keyframes, loud audio chunks and the preview video."""
        tenant_id, asset_id, digest = target.tenant_id, target.asset_id, target.digest
        for kind, file in (
            (DerivativeKind.THUMBNAIL, analysis.thumbnail),
            (DerivativeKind.PREVIEW, analysis.preview),
        ):
            await self._put(output, file, self._managed.derivative_key(tenant_id, asset_id, kind))
        keyframes = []
        for index, scene in enumerate(analysis.scenes):
            key = self._managed.keyframe_key(tenant_id, asset_id, digest, index)
            await self._put(output, scene.keyframe, key)
            keyframes.append(key)
        audio = []
        threshold = self._config.video.silence_dbfs
        for index, chunk in enumerate(analysis.audio):
            if chunk.peak_dbfs < threshold:
                continue
            key = self._managed.audio_key(tenant_id, asset_id, digest, index)
            with await asyncio.to_thread(open_output, output, chunk.file, chunk.size) as stream:
                await self._managed.bucket.upload_file(key, stream, AUDIO_TYPE)
            audio.append(
                {"key": key, "start_ms": chunk.start_ms, "end_ms": chunk.end_ms, "size": chunk.size}
            )
        if proxy is not None:
            key = self._managed.derivative_key(tenant_id, asset_id, DerivativeKind.PROXY)
            with await asyncio.to_thread(open_output, output, proxy.file, proxy.size) as stream:
                await self._managed.bucket.upload_file(key, stream, PROXY_TYPE)
        return StoredVideo(
            probe,
            analysis,
            proxy,
            proxy_error,
            keyframes,
            audio,
            self._transcript_status(probe, transcribe, audio),
        )

    @staticmethod
    def _transcript_status(
        probe: VideoProbe, transcribe: bool, audio: list[dict[str, Any]]
    ) -> TranscriptStatus:
        """Decide whether the speech of a video goes to a provider."""
        if probe.audio_codec is None:
            return TranscriptStatus.NONE
        if not transcribe:
            return TranscriptStatus.UNAVAILABLE
        return TranscriptStatus.PENDING if audio else TranscriptStatus.SILENT

    async def _commit(
        self,
        target: AssetTarget,
        sha256: bytes,
        media_type: str,
        stored: StoredVideo,
        usage_key: str,
        *,
        describe: bool,
    ) -> bool:
        """Record metadata, derivatives and scenes, then queue the description and transcript."""
        probe, analysis = stored.probe, stored.analysis
        async with self._session_factory() as db, db.begin():
            await set_worker_context(db, target.tenant_id)
            asset = await db.get(Asset, target.asset_id, with_for_update=True)
            if (
                asset is None
                or asset.status in (AssetStatus.MISSING, AssetStatus.DELETED)
                or version_digest(asset.version) != target.digest
            ):
                return False
            asset.sha256 = sha256
            asset.media_type = media_type
            asset.width, asset.height = probe.width, probe.height
            asset.orientation = None
            asset.duration_ms = analysis.duration_ms
            asset.captured_at = probe.captured_at
            asset.latitude = _coordinate(probe.latitude)
            asset.longitude = _coordinate(probe.longitude)
            asset.phash = analysis.phash
            asset.status = AssetStatus.READY
            asset.error_code = None
            asset.indexed_at = utcnow()
            await self._record_derivatives(db, target, stored)
            await self._record_video(db, target, stored)
            seconds = -(-analysis.duration_ms // 1000)  # whole seconds, rounded up
            await self._quotas.record(
                db, target.tenant_id, UsageKind.VIDEO_SECONDS_INDEXED, seconds, usage_key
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
            if stored.transcript == TranscriptStatus.PENDING:
                await self._jobs.enqueue(
                    db,
                    transcribe_job(
                        target.tenant_id, target.asset_id, target.digest, force=target.force
                    ),
                )
        return True

    async def _record_derivatives(
        self, db: AsyncSession, target: AssetTarget, stored: StoredVideo
    ) -> None:
        """Upsert the poster images and the preview video, and drop an old preview video."""
        analysis, proxy = stored.analysis, stored.proxy
        rows: list[tuple[DerivativeKind, str, int, int, int]] = [
            (
                DerivativeKind.THUMBNAIL,
                IMAGE_TYPE,
                analysis.thumbnail.width,
                analysis.thumbnail.height,
                analysis.thumbnail.size,
            ),
            (
                DerivativeKind.PREVIEW,
                IMAGE_TYPE,
                analysis.preview.width,
                analysis.preview.height,
                analysis.preview.size,
            ),
        ]
        if proxy is not None:
            rows.append((DerivativeKind.PROXY, PROXY_TYPE, proxy.width, proxy.height, proxy.size))
        else:
            await db.execute(
                delete(Derivative).where(
                    Derivative.tenant_id == target.tenant_id,
                    Derivative.asset_id == target.asset_id,
                    Derivative.kind == DerivativeKind.PROXY,
                )
            )
        for kind, media_type, width, height, size in rows:
            values = {
                "key": self._managed.derivative_key(target.tenant_id, target.asset_id, kind),
                "version": target.digest,
                "media_type": media_type,
                "width": width,
                "height": height,
                "size": size,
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

    @staticmethod
    async def _record_video(db: AsyncSession, target: AssetTarget, stored: StoredVideo) -> None:
        """Replace the stream metadata and the segments of the video."""
        probe = stored.probe
        values: dict[str, Any] = {
            "version": target.digest,
            "container": probe.container,
            "video_codec": probe.video_codec,
            "audio_codec": probe.audio_codec,
            "frame_rate": probe.frame_rate,
            "audio": stored.audio,
            "proxy_error": stored.proxy_error,
            "transcript_status": stored.transcript,
            "transcript_provider": None,
            "transcript_model": None,
            "transcript_language": None,
        }
        statement = insert(Video).values(
            tenant_id=target.tenant_id, asset_id=target.asset_id, **values
        )
        await db.execute(
            statement.on_conflict_do_update(
                index_elements=[Video.tenant_id, Video.asset_id], set_=values
            )
        )
        await db.execute(
            delete(VideoSegment).where(
                VideoSegment.tenant_id == target.tenant_id,
                VideoSegment.asset_id == target.asset_id,
            )
        )
        db.add_all(
            VideoSegment(
                tenant_id=target.tenant_id,
                asset_id=target.asset_id,
                version=target.digest,
                kind=SegmentKind.SCENE,
                position=index,
                start_ms=scene.start_ms,
                end_ms=scene.end_ms,
                keyframe_key=key,
                keyframe_width=scene.keyframe.width,
                keyframe_height=scene.keyframe.height,
                keyframe_size=scene.keyframe.size,
            )
            for index, (scene, key) in enumerate(
                zip(stored.analysis.scenes, stored.keyframes, strict=True)
            )
        )
