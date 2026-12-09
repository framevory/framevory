from collections.abc import Sequence
from typing import Any

from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from framevory.ai.errors import AiUnavailableError
from framevory.ai.gateway import AiGateway
from framevory.ai.ports import AudioInput, TranscriptSegment
from framevory.assets.models import Asset
from framevory.common.errors import DomainError
from framevory.config.schema import EmbeddingTaskConfig
from framevory.db.context import set_worker_context
from framevory.jobs.models import Job
from framevory.jobs.runner import PermanentJobError
from framevory.jobs.service import JobQueue
from framevory.media.jobs import AssetTarget, embed_job, version_digest
from framevory.media.models import SegmentKind, TranscriptStatus, Video, VideoSegment
from framevory.media.video_text import speech_windows
from framevory.storage.managed import ManagedStore

AUDIO_TYPE = "audio/ogg"
WINDOW_MS = 30_000
WINDOW_CHARS = 1000


def shift(segments: Sequence[TranscriptSegment], chunk: dict[str, Any]) -> list[TranscriptSegment]:
    """Move chunk-relative times onto the video timeline and keep them inside the chunk."""
    start, end = int(chunk["start_ms"]), int(chunk["end_ms"])
    shifted = []
    for segment in segments:
        first = min(start + max(0, segment.start_ms), end - 1)
        last = min(start + max(segment.end_ms, segment.start_ms + 1), end)
        shifted.append(TranscriptSegment(first, max(last, first + 1), segment.text))
    return shifted


class AssetTranscriber:
    """Transcribe the audio chunks of a video and store its speech segments."""

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        managed: ManagedStore,
        gateway: AiGateway,
        jobs: JobQueue,
        profiles: Sequence[EmbeddingTaskConfig],
    ) -> None:
        self._session_factory = session_factory
        self._managed = managed
        self._gateway = gateway
        self._jobs = jobs
        self._profiles = tuple(profiles)

    async def __call__(self, job: Job) -> None:
        """Transcribe the video version of a job; the last failed attempt records the failure."""
        target = AssetTarget.of(job)
        if target is None:
            return
        try:
            await self._transcribe(target)
        except PermanentJobError:
            await self._set_status(target, TranscriptStatus.FAILED)
            raise
        except Exception:
            if job.attempt >= job.max_attempts:
                await self._set_status(target, TranscriptStatus.FAILED)
            raise

    async def _transcribe(self, target: AssetTarget) -> None:
        """Send each chunk once, keeping finished chunks across retries, then store the speech."""
        async with self._session_factory() as db, db.begin():
            await set_worker_context(db, target.tenant_id)
            video = await db.get(Video, (target.tenant_id, target.asset_id))
            if video is None or video.version != target.digest:
                return
            if video.transcript_status != TranscriptStatus.PENDING and not target.force:
                return
            chunks = [dict(chunk) for chunk in video.audio]
        for index, chunk in enumerate(chunks):
            if "segments" in chunk and not target.force:
                continue
            data = b"".join([part async for part in self._managed.bucket.stream(chunk["key"])])
            try:
                result = await self._gateway.transcribe(
                    target.tenant_id,
                    AudioInput(data, AUDIO_TYPE, file_name=f"audio-{index:04d}.ogg"),
                    purpose="indexing",
                    idempotency_key=f"{target.usage_key}:{index}",
                )
            except AiUnavailableError:
                raise
            except DomainError as exc:
                raise PermanentJobError(exc.code) from exc
            transcript = result.transcript
            chunk["segments"] = [
                [segment.start_ms, segment.end_ms, segment.text]
                for segment in shift(transcript.segments, chunk)
            ]
            chunk["language"] = transcript.language
            chunk["provider"], chunk["model"] = result.served.provider, result.served.model
            if not await self._save_chunk(target, chunks):
                return
        await self._finish(target, chunks)

    async def _save_chunk(self, target: AssetTarget, chunks: list[dict[str, Any]]) -> bool:
        """Keep the transcribed chunks so that a retry does not send them again."""
        async with self._session_factory() as db, db.begin():
            await set_worker_context(db, target.tenant_id)
            video = await db.get(Video, (target.tenant_id, target.asset_id), with_for_update=True)
            if video is None or video.version != target.digest:
                return False
            video.audio = chunks
        return True

    async def _finish(self, target: AssetTarget, chunks: list[dict[str, Any]]) -> None:
        """Replace the speech segments, record provenance, queue embeddings, drop the audio."""
        segments = [
            TranscriptSegment(int(start), int(end), str(text))
            for chunk in chunks
            for start, end, text in chunk.get("segments", [])
        ]
        windows = speech_windows(segments, WINDOW_MS, WINDOW_CHARS)
        async with self._session_factory() as db, db.begin():
            await set_worker_context(db, target.tenant_id)
            asset = await db.get(Asset, target.asset_id)
            video = await db.get(Video, (target.tenant_id, target.asset_id), with_for_update=True)
            if (
                asset is None
                or video is None
                or video.version != target.digest
                or version_digest(asset.version) != target.digest
            ):
                return
            await db.execute(
                delete(VideoSegment).where(
                    VideoSegment.tenant_id == target.tenant_id,
                    VideoSegment.asset_id == target.asset_id,
                    VideoSegment.kind == SegmentKind.SPEECH,
                )
            )
            limit = asset.duration_ms or None
            db.add_all(
                VideoSegment(
                    tenant_id=target.tenant_id,
                    asset_id=target.asset_id,
                    version=target.digest,
                    kind=SegmentKind.SPEECH,
                    position=position,
                    start_ms=window.start_ms,
                    end_ms=max(window.start_ms + 1, min(window.end_ms, limit or window.end_ms)),
                    text=window.text,
                )
                for position, window in enumerate(windows)
                if limit is None or window.start_ms < limit
            )
            video.transcript_status = TranscriptStatus.DONE
            if chunks:
                video.transcript_provider = chunks[-1].get("provider")
                video.transcript_model = chunks[-1].get("model")
                languages = (chunk.get("language") for chunk in chunks)
                video.transcript_language = next(filter(None, languages), None)
            video.audio = []
            for settings in self._profiles:
                await self._jobs.enqueue(
                    db,
                    embed_job(
                        target.tenant_id,
                        target.asset_id,
                        target.digest,
                        settings.profile,
                        force=False,
                        scope="speech",
                    ),
                )
        for chunk in chunks:
            await self._managed.bucket.delete(chunk["key"])

    async def _set_status(self, target: AssetTarget, status: TranscriptStatus) -> None:
        """Record the transcript state of the job's video version."""
        async with self._session_factory() as db, db.begin():
            await set_worker_context(db, target.tenant_id)
            video = await db.get(Video, (target.tenant_id, target.asset_id), with_for_update=True)
            if video is not None and video.version == target.digest:
                video.transcript_status = status
