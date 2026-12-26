from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Annotated

from pydantic import AnyHttpUrl, BaseModel, ConfigDict, Field, StringConstraints

from framevory.common.egress import check_endpoint
from framevory.config.schema import BucketName
from framevory.storage.s3 import S3Bucket, S3Location, open_bucket

S3Prefix = Annotated[str, StringConstraints(max_length=1024, pattern=r"^([^/\x00][^\x00]*)?$")]


class S3Settings(BaseModel):
    """Where an external bucket is; credentials are stored apart, encrypted."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    endpoint: AnyHttpUrl
    region: str = Field(default="us-east-1", min_length=1, max_length=64)
    bucket: BucketName
    prefix: S3Prefix = ""
    path_style: bool = True

    def same_bucket(self, other: "S3Settings") -> bool:
        """Tell whether both settings name the same bucket of the same endpoint."""
        return (self.endpoint, self.bucket) == (other.endpoint, other.bucket)


class S3Credentials(BaseModel):
    """Access key pair for an external bucket."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    access_key: str = Field(min_length=1, max_length=256)
    secret_key: str = Field(min_length=1, max_length=256)


@asynccontextmanager
async def open_external(
    settings: S3Settings, credentials: S3Credentials, *, allow_private: bool
) -> AsyncIterator[S3Bucket]:
    """Open a bucket that an organization named, when policy allows its address."""
    await check_endpoint(str(settings.endpoint), allow_private=allow_private)
    location = S3Location(
        endpoint=str(settings.endpoint).rstrip("/"),
        region=settings.region,
        bucket=settings.bucket,
        path_style=settings.path_style,
        access_key=credentials.access_key,
        secret_key=credentials.secret_key,
    )
    async with open_bucket(location, guard_egress=True, allow_private=allow_private) as bucket:
        yield bucket
