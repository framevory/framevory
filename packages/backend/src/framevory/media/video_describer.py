import dataclasses
import hashlib
from typing import Any
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from framevory.ai.description import (
    VISION_PROMPT_VERSION,
    ImageContext,
    ImageDescription,
    description_text,
)
from framevory.ai.errors import AiUnavailableError
from framevory.ai.gateway import AiGateway
from framevory.common.errors import DomainError
from framevory.db.context import set_worker_context
from framevory.jobs.runner import PermanentJobError
from framevory.media.jobs import AssetTarget
from framevory.media.models import SegmentKind, VideoSegment
from framevory.media.video_text import clock, merge_captions
from framevory.storage.managed import ManagedStore

KEYFRAME_TYPE = "image/jpeg"


class VideoDescriber:
    """Caption the scene keyframes of a video and merge them into its description."""

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        managed: ManagedStore,
        gateway: AiGateway,
        language: str,
    ) -> None:
        self._session_factory = session_factory
        self._managed = managed
        self._gateway = gateway
        self._language = language

    async def describe(
        self, target: AssetTarget, context: ImageContext, duration_ms: int
    ) -> dict[str, Any] | None:
        """Caption each scene that has no caption yet; return the merged description values."""
        async with self._session_factory() as db, db.begin():
            await set_worker_context(db, target.tenant_id)
            scenes = (
                await db.execute(
                    select(
                        VideoSegment.id,
                        VideoSegment.position,
                        VideoSegment.start_ms,
                        VideoSegment.end_ms,
                        VideoSegment.keyframe_key,
                        VideoSegment.caption,
                    )
                    .where(
                        VideoSegment.tenant_id == target.tenant_id,
                        VideoSegment.asset_id == target.asset_id,
                        VideoSegment.kind == SegmentKind.SCENE,
                        VideoSegment.version == target.digest,
                    )
                    .order_by(VideoSegment.position)
                )
            ).all()
        captions: list[dict[str, Any]] = []
        failure: DomainError | None = None
        for segment_id, position, start_ms, end_ms, key, caption in scenes:
            if caption is None or target.force:
                if key is None:
                    continue
                span = f"{clock(start_ms)} to {clock(end_ms)} of {clock(duration_ms)}"
                try:
                    caption = await self._caption(
                        target, key, position, dataclasses.replace(context, video_time=span)
                    )
                except AiUnavailableError:
                    raise
                except DomainError as exc:
                    failure = exc
                    continue
                if not await self._save(target, segment_id, caption):
                    return None
            captions.append(caption)
        if not captions:
            if failure is not None:
                raise PermanentJobError(failure.code) from failure
            return None
        return self._merged(target, captions)

    async def _caption(
        self, target: AssetTarget, key: str, position: int, context: ImageContext
    ) -> dict[str, Any]:
        """Describe one keyframe and keep its provenance."""
        image = b"".join([chunk async for chunk in self._managed.bucket.stream(key)])
        described = await self._gateway.describe_image(
            target.tenant_id,
            image,
            KEYFRAME_TYPE,
            context,
            purpose="indexing",
            idempotency_key=f"{target.usage_key}:{position}",
            language=self._language,
        )
        served = described.served
        return {
            "data": described.description.model_dump(mode="json"),
            "provider": served.provider,
            "model": served.model,
            "model_revision": served.model_revision,
            "prompt_version": described.prompt_version,
            "input_sha256": described.input_sha256,
        }

    async def _save(self, target: AssetTarget, segment_id: UUID, caption: dict[str, Any]) -> bool:
        """Store a scene caption unless the video changed meanwhile."""
        text = description_text(ImageDescription.model_validate(caption["data"]))
        async with self._session_factory() as db, db.begin():
            await set_worker_context(db, target.tenant_id)
            saved = await db.scalar(
                update(VideoSegment)
                .where(
                    VideoSegment.tenant_id == target.tenant_id,
                    VideoSegment.id == segment_id,
                    VideoSegment.version == target.digest,
                )
                .values(caption=caption, text=text)
                .returning(VideoSegment.id)
            )
        return saved is not None

    @staticmethod
    def _merged(target: AssetTarget, captions: list[dict[str, Any]]) -> dict[str, Any]:
        """Return the description values of a video from its scene captions."""
        merged = merge_captions(
            [ImageDescription.model_validate(caption["data"]) for caption in captions]
        )
        last = captions[-1]
        inputs = "".join(str(caption["input_sha256"]) for caption in captions)
        return {
            "version": target.digest,
            "provider": last["provider"],
            "model": last["model"],
            "model_revision": last["model_revision"],
            "prompt_version": VISION_PROMPT_VERSION,
            "input_sha256": hashlib.sha256(inputs.encode()).hexdigest(),
            "language": merged.language,
            "data": merged.model_dump(mode="json"),
            "text": description_text(merged),
        }
