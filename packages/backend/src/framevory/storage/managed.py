from collections.abc import AsyncIterator, Collection
from contextlib import asynccontextmanager
from uuid import UUID

from framevory.config.schema import S3StorageConfig
from framevory.config.secrets import SecretResolver
from framevory.storage.s3 import S3Bucket, S3Location, S3SourceReader, open_bucket


def managed_location(config: S3StorageConfig, secrets: SecretResolver) -> S3Location:
    """Build the location of the managed bucket from configuration."""
    return S3Location(
        endpoint=str(config.endpoint).rstrip("/"),
        region=config.region,
        bucket=config.bucket,
        path_style=config.path_style,
        access_key=secrets.resolve(config.access_key_ref).get_secret_value(),
        secret_key=secrets.resolve(config.secret_key_ref).get_secret_value(),
    )


class ManagedStore:
    """The instance bucket for uploaded originals, with one key prefix per organization."""

    def __init__(self, bucket: S3Bucket) -> None:
        self.bucket = bucket

    @staticmethod
    def tenant_prefix(tenant_id: UUID) -> str:
        """Return the key prefix that holds an organization's objects."""
        return f"tenants/{tenant_id}/"

    @staticmethod
    def upload_external_id(upload_id: UUID) -> str:
        """Return the external id of the object that an upload writes."""
        return f"uploads/{upload_id}"

    def upload_key(self, tenant_id: UUID, upload_id: UUID) -> str:
        """Return the full key of the object that an upload writes."""
        return self.tenant_prefix(tenant_id) + self.upload_external_id(upload_id)

    def object_key(self, tenant_id: UUID, external_id: str) -> str:
        """Return the full key of an organization's object from its external id."""
        return self.tenant_prefix(tenant_id) + external_id

    def export_key(self, tenant_id: UUID, export_id: UUID) -> str:
        """Return the key of an organization export archive."""
        return f"{self.tenant_prefix(tenant_id)}exports/{export_id}.zip"

    def derivatives_prefix(self, tenant_id: UUID, asset_id: UUID) -> str:
        """Return the key prefix that holds every generated file of an asset."""
        return f"{self.tenant_prefix(tenant_id)}derivatives/{asset_id}/"

    def derivative_key(self, tenant_id: UUID, asset_id: UUID, kind: str) -> str:
        """Return the key of a generated image or preview video of an asset."""
        extension = "mp4" if kind == "proxy" else "jpg"
        return f"{self.derivatives_prefix(tenant_id, asset_id)}{kind}.{extension}"

    def keyframe_key(self, tenant_id: UUID, asset_id: UUID, digest: str, index: int) -> str:
        """Return the key of one scene keyframe of a video version."""
        return f"{self.derivatives_prefix(tenant_id, asset_id)}keyframes/{digest}/{index:03d}.jpg"

    def audio_key(self, tenant_id: UUID, asset_id: UUID, digest: str, index: int) -> str:
        """Return the key of one audio chunk of a video version, kept until transcription."""
        return f"{self.derivatives_prefix(tenant_id, asset_id)}audio/{digest}/{index:04d}.ogg"

    async def delete_derivatives(
        self, tenant_id: UUID, asset_id: UUID, keep: Collection[str] = frozenset()
    ) -> None:
        """Delete the generated files of an asset, except the listed keys."""
        prefix = self.derivatives_prefix(tenant_id, asset_id)
        stale = [key async for key, _, _, _ in self.bucket.iter_keys(prefix) if key not in keep]
        for key in stale:
            await self.bucket.delete(key)

    def reader(self, tenant_id: UUID) -> S3SourceReader:
        """Return a reader limited to one organization's objects."""
        return S3SourceReader(self.bucket, self.tenant_prefix(tenant_id))


@asynccontextmanager
async def open_managed_store(
    config: S3StorageConfig, secrets: SecretResolver
) -> AsyncIterator[ManagedStore]:
    """Open the managed bucket, creating it on first use."""
    async with open_bucket(managed_location(config, secrets)) as bucket:
        await bucket.ensure_exists()
        yield ManagedStore(bucket)
