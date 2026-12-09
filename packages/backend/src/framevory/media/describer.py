import hashlib
import math
from collections.abc import Sequence
from pathlib import PurePosixPath

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from framevory.ai.description import VISION_PROMPT_VERSION, ImageContext, ImageDescription
from framevory.ai.errors import AiUnavailableError
from framevory.ai.gateway import AiGateway
from framevory.assets.models import Asset, AssetStatus
from framevory.common.errors import DomainError
from framevory.config.schema import EmbeddingTaskConfig
from framevory.db.context import set_worker_context
from framevory.jobs.models import Job
from framevory.jobs.runner import PermanentJobError
from framevory.jobs.service import JobQueue
from framevory.media.jobs import AssetTarget, embed_job, version_digest
from framevory.media.models import (
    Derivative,
    DerivativeKind,
    Description,
    Embedding,
)
from framevory.search.profiles import ensure_profile
from framevory.sources.models import Source, SourceKind
from framevory.storage.managed import ManagedStore

LISTS = (
    ("Objects", "objects"),
    ("Actions", "actions"),
    ("Tags", "tags"),
    ("Colors", "colors"),
    ("Visible text", "visible_text"),
)


def description_text(description: ImageDescription) -> str:
    """Flatten a description into the text that search and embeddings use."""
    parts = [description.description]
    if description.setting:
        parts.append(f"Setting: {description.setting}")
    for label, field in LISTS:
        values: list[str] = getattr(description, field)
        if values:
            parts.append(f"{label}: {', '.join(values)}")
    return "\n".join(parts)


def embedding_text(caption: str | None, description: str) -> str:
    """Return the text that an embedding represents: the human caption, then the AI description."""
    return f"{caption}\n{description}" if caption else description


def normalized(vector: Sequence[float]) -> list[float]:
    """Scale a vector to unit length so that inner product equals cosine similarity."""
    norm = math.sqrt(sum(value * value for value in vector))
    if norm == 0 or not math.isfinite(norm):
        raise PermanentJobError("ai_invalid_output")
    return [value / norm for value in vector]


def _permanent(exc: DomainError) -> Exception:
    """Keep provider outages retryable and make every other AI refusal final."""
    return exc if isinstance(exc, AiUnavailableError) else PermanentJobError(exc.code)


def _folder(external_id: str) -> str | None:
    """Return the folder path of a file in an external source."""
    parent = str(PurePosixPath(external_id).parent)
    return None if parent in ("", ".") else parent


def _ready(asset: Asset | None, target: AssetTarget) -> bool:
    """Tell whether the asset is indexed at the version of the job."""
    return (
        asset is not None
        and asset.status == AssetStatus.READY
        and version_digest(asset.version) == target.digest
    )


class AssetDescriber:
    """Describe the preview of an asset with the vision provider of its organization."""

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        managed: ManagedStore,
        gateway: AiGateway,
        jobs: JobQueue,
        profiles: Sequence[EmbeddingTaskConfig],
        language: str,
    ) -> None:
        self._session_factory = session_factory
        self._managed = managed
        self._gateway = gateway
        self._jobs = jobs
        self._profiles = tuple(profiles)
        self._language = language

    async def __call__(self, job: Job) -> None:
        """Describe the asset version of a job unless its description is current."""
        target = AssetTarget.of(job)
        if target is None:
            return
        async with self._session_factory() as db, db.begin():
            await set_worker_context(db, target.tenant_id)
            asset = await db.get(Asset, target.asset_id)
            if asset is None or not _ready(asset, target):
                return
            current = await db.get(Description, (target.tenant_id, target.asset_id))
            if (
                not target.force
                and current is not None
                and current.version == target.digest
                and current.prompt_version == VISION_PROMPT_VERSION
            ):
                await self._enqueue_embedding(db, target)
                return
            preview = await db.get(
                Derivative, (target.tenant_id, target.asset_id, DerivativeKind.PREVIEW)
            )
            if preview is None or preview.version != target.digest:
                return
            kind = await db.scalar(select(Source.kind).where(Source.id == asset.source_id))
            context = ImageContext(
                file_name=asset.name,
                folder=None if kind == SourceKind.MANAGED else _folder(asset.external_id),
                captured_at=asset.captured_at.isoformat() if asset.captured_at else None,
            )
            key, preview_type = preview.key, preview.media_type
        image = b"".join([chunk async for chunk in self._managed.bucket.stream(key)])
        try:
            described = await self._gateway.describe_image(
                target.tenant_id,
                image,
                preview_type,
                context,
                purpose="indexing",
                idempotency_key=target.usage_key,
                language=self._language,
            )
        except DomainError as exc:
            raise _permanent(exc) from exc
        values = {
            "version": target.digest,
            "provider": described.served.provider,
            "model": described.served.model,
            "model_revision": described.served.model_revision,
            "prompt_version": described.prompt_version,
            "input_sha256": described.input_sha256,
            "language": described.description.language,
            "data": described.description.model_dump(mode="json"),
            "text": description_text(described.description),
        }
        async with self._session_factory() as db, db.begin():
            await set_worker_context(db, target.tenant_id)
            if not _ready(await db.get(Asset, target.asset_id, with_for_update=True), target):
                return
            statement = insert(Description).values(
                tenant_id=target.tenant_id, asset_id=target.asset_id, **values
            )
            await db.execute(
                statement.on_conflict_do_update(
                    index_elements=[Description.tenant_id, Description.asset_id],
                    set_={**values, "updated_at": statement.excluded.updated_at},
                )
            )
            await self._enqueue_embedding(db, target)

    async def _enqueue_embedding(self, db: AsyncSession, target: AssetTarget) -> None:
        """Queue one embedding of the description for each configured profile."""
        for settings in self._profiles:
            await self._jobs.enqueue(
                db,
                embed_job(
                    target.tenant_id,
                    target.asset_id,
                    target.digest,
                    settings.profile,
                    force=target.force,
                ),
            )


class AssetEmbedder:
    """Embed the description of an asset with the profile that its job names."""

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        gateway: AiGateway,
        profiles: Sequence[EmbeddingTaskConfig],
    ) -> None:
        self._session_factory = session_factory
        self._gateway = gateway
        self._profiles = tuple(profiles)

    def _settings(self, job: Job) -> EmbeddingTaskConfig | None:
        """Return the configuration of the job's profile; older jobs use the default one."""
        name = job.payload.get("profile")
        if name is None:
            return self._profiles[0] if self._profiles else None
        return next((item for item in self._profiles if item.profile == name), None)

    async def __call__(self, job: Job) -> None:
        """Embed the description of the job's asset version unless the vector is current."""
        target = AssetTarget.of(job)
        settings = self._settings(job)
        if target is None or settings is None:
            return
        async with self._session_factory() as db, db.begin():
            await set_worker_context(db, target.tenant_id)
            description = await db.get(Description, (target.tenant_id, target.asset_id))
            asset = await db.get(Asset, target.asset_id)
            if asset is None or description is None or description.version != target.digest:
                return
            default = settings is self._profiles[0]
            profile_id = (await ensure_profile(db, settings, default=default)).id
            text = embedding_text(asset.caption, description.text)
            text_sha256 = hashlib.sha256(text.encode()).digest()
            current = await db.get(Embedding, (target.tenant_id, target.asset_id, profile_id))
            if not target.force and current is not None and current.text_sha256 == text_sha256:
                return
        try:
            embedded = await self._gateway.embed(
                target.tenant_id,
                [text],
                purpose="indexing",
                idempotency_key=target.usage_key,
                profile=settings.profile,
            )
        except DomainError as exc:
            raise _permanent(exc) from exc
        vector = normalized(embedded.vectors[0])
        async with self._session_factory() as db, db.begin():
            await set_worker_context(db, target.tenant_id)
            description = await db.get(Description, (target.tenant_id, target.asset_id))
            asset = await db.get(Asset, target.asset_id)
            if (
                asset is None
                or description is None
                or description.version != target.digest
                or hashlib.sha256(embedding_text(asset.caption, description.text).encode()).digest()
                != text_sha256
            ):
                return
            statement = insert(Embedding).values(
                tenant_id=target.tenant_id,
                asset_id=target.asset_id,
                profile_id=profile_id,
                text_sha256=text_sha256,
                vector=vector,
            )
            await db.execute(
                statement.on_conflict_do_update(
                    index_elements=[Embedding.tenant_id, Embedding.asset_id, Embedding.profile_id],
                    set_={
                        "text_sha256": text_sha256,
                        "vector": vector,
                        "created_at": statement.excluded.created_at,
                    },
                )
            )
