import hashlib
from dataclasses import dataclass
from uuid import UUID, uuid4

from framevory.jobs.models import Job
from framevory.jobs.service import JobRequest

INDEX_KIND = "asset.index"
DESCRIBE_KIND = "asset.describe"
EMBED_KIND = "asset.embed"
TRANSCRIBE_KIND = "asset.transcribe"


def version_digest(version: str) -> str:
    """Return a short stable digest of an asset version for keys and comparisons."""
    return hashlib.sha256(version.encode()).hexdigest()[:16]


def _payload(asset_id: UUID, digest: str, *, force: bool) -> dict[str, object]:
    """Describe the asset version of a job; each request gets its own run id for accounting."""
    return {"asset_id": str(asset_id), "version": digest, "force": force, "run": uuid4().hex}


def index_job(tenant_id: UUID, asset_id: UUID, version: str, *, force: bool = False) -> JobRequest:
    """Decode an asset version, store derivatives and metadata, then describe it."""
    digest = version_digest(version)
    return JobRequest(
        kind=INDEX_KIND,
        queue="media_cpu",
        idempotency_key=f"{INDEX_KIND}:{asset_id}:{digest}",
        tenant_id=tenant_id,
        payload=_payload(asset_id, digest, force=force),
    )


def describe_job(tenant_id: UUID, asset_id: UUID, digest: str, *, force: bool) -> JobRequest:
    """Ask the vision provider to describe the preview of an asset version."""
    return JobRequest(
        kind=DESCRIBE_KIND,
        queue="inference",
        idempotency_key=f"{DESCRIBE_KIND}:{asset_id}:{digest}",
        tenant_id=tenant_id,
        payload=_payload(asset_id, digest, force=force),
    )


def transcribe_job(tenant_id: UUID, asset_id: UUID, digest: str, *, force: bool) -> JobRequest:
    """Ask the transcription provider for the speech of a video version."""
    return JobRequest(
        kind=TRANSCRIBE_KIND,
        queue="inference",
        idempotency_key=f"{TRANSCRIBE_KIND}:{asset_id}:{digest}",
        tenant_id=tenant_id,
        payload=_payload(asset_id, digest, force=force),
    )


def embed_job(
    tenant_id: UUID,
    asset_id: UUID,
    digest: str,
    profile: str,
    *,
    force: bool,
    scope: str | None = None,
) -> JobRequest:
    """Embed the texts of an asset version with one profile; a scope runs beside other runs."""
    suffix = f":{scope}" if scope else ""
    return JobRequest(
        kind=EMBED_KIND,
        queue="embeddings",
        idempotency_key=f"{EMBED_KIND}:{asset_id}:{digest}:{profile}{suffix}",
        tenant_id=tenant_id,
        payload={**_payload(asset_id, digest, force=force), "profile": profile},
    )


@dataclass(frozen=True)
class AssetTarget:
    """The asset version that a media job works on."""

    tenant_id: UUID
    asset_id: UUID
    digest: str
    force: bool
    usage_key: str

    @classmethod
    def of(cls, job: Job) -> "AssetTarget | None":
        """Read the target of a job; jobs without an organization have none."""
        if job.tenant_id is None:
            return None
        payload = job.payload
        return cls(
            tenant_id=job.tenant_id,
            asset_id=UUID(str(payload["asset_id"])),
            digest=str(payload["version"]),
            force=bool(payload.get("force", False)),
            usage_key=f"{job.idempotency_key}:{payload.get('run', '')}",
        )
