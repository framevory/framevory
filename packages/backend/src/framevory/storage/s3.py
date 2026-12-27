import asyncio
import ipaddress
import socket
from collections.abc import AsyncGenerator, AsyncIterator, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, BinaryIO

import aiohttp
from aiobotocore.config import AioConfig
from aiobotocore.session import get_session
from aiohttp.abc import AbstractResolver, ResolveResult
from aiohttp.resolver import DefaultResolver
from botocore.exceptions import BotoCoreError, ClientError

from framevory.common.egress import address_allowed
from framevory.storage.media_types import media_type_for
from framevory.storage.ports import (
    STREAM_CHUNK_BYTES,
    ByteRange,
    Capabilities,
    ObjectInfo,
    ObjectNotFoundError,
    StorageUnavailableError,
)

if TYPE_CHECKING:
    from types_aiobotocore_s3 import S3Client
    from types_aiobotocore_s3.type_defs import CompletedPartTypeDef

MISSING_CODES = frozenset({"404", "NoSuchKey", "NotFound", "NoSuchUpload"})
MISSING_BUCKET_CODES = frozenset({"404", "NoSuchBucket", "NotFound"})
UPLOAD_PART_BYTES = 16 * 1024**2
UPLOAD_PREFIX = "framevory-uploads/"


@dataclass(frozen=True)
class S3Location:
    """Where a bucket is and how to sign requests to it."""

    endpoint: str
    region: str
    bucket: str
    path_style: bool
    access_key: str
    secret_key: str


@dataclass(frozen=True)
class UploadedPart:
    """A stored part of a multipart upload."""

    number: int
    etag: str


class GuardedResolver(AbstractResolver):
    """Resolve host names and drop addresses that the egress policy forbids."""

    def __init__(self, *, allow_private: bool) -> None:
        self._inner = DefaultResolver()
        self._allow_private = allow_private

    async def resolve(
        self, host: str, port: int = 0, family: socket.AddressFamily = socket.AF_INET
    ) -> list[ResolveResult]:
        """Return only allowed addresses; fail when none remain."""
        results = await self._inner.resolve(host, port, family)
        allowed = [
            result
            for result in results
            if address_allowed(
                ipaddress.ip_address(result["host"]), allow_private=self._allow_private
            )
        ]
        if not allowed or len(allowed) != len(results):
            raise OSError("The endpoint address is not allowed")
        return allowed

    async def close(self) -> None:
        """Release the wrapped resolver."""
        await self._inner.close()


def _client_error_code(exc: ClientError) -> str:
    """Return the S3 error code of a failed request."""
    return str(exc.response.get("Error", {}).get("Code", ""))


class S3Bucket:
    """Operations on one bucket through an open S3 client."""

    def __init__(self, client: "S3Client", bucket: str) -> None:
        self._client = client
        self.bucket = bucket

    async def check(self) -> None:
        """Verify that the bucket exists and the credentials can read it."""
        try:
            await self._client.head_bucket(Bucket=self.bucket)
        except (ClientError, BotoCoreError, aiohttp.ClientError, OSError) as exc:
            raise StorageUnavailableError("The bucket cannot be reached") from exc

    async def ensure_exists(self) -> None:
        """Create the bucket when it does not exist yet."""
        try:
            await self._client.head_bucket(Bucket=self.bucket)
        except ClientError as exc:
            if _client_error_code(exc) not in MISSING_BUCKET_CODES:
                raise StorageUnavailableError("The bucket cannot be reached") from exc
            await self._client.create_bucket(Bucket=self.bucket)

    async def iter_keys(
        self, prefix: str = "", start_after: str | None = None
    ) -> AsyncGenerator[tuple[str, int, str, Any]]:
        """Yield key, size, ETag and modification time in key order."""
        paginator = self._client.get_paginator("list_objects_v2")
        arguments: dict[str, Any] = {"Bucket": self.bucket, "Prefix": prefix}
        if start_after:
            arguments["StartAfter"] = start_after
        try:
            async for page in paginator.paginate(**arguments):
                for item in page.get("Contents", []):
                    yield (
                        item["Key"],
                        item.get("Size", 0),
                        item.get("ETag", "").strip('"'),
                        item.get("LastModified"),
                    )
        except (ClientError, BotoCoreError, aiohttp.ClientError, OSError) as exc:
            raise StorageUnavailableError("The bucket cannot be listed") from exc

    async def head(self, key: str) -> tuple[int, str, Any]:
        """Return size, ETag and modification time of one object."""
        try:
            response = await self._client.head_object(Bucket=self.bucket, Key=key)
        except ClientError as exc:
            if _client_error_code(exc) in MISSING_CODES:
                raise ObjectNotFoundError("Object not found") from exc
            raise StorageUnavailableError("The object cannot be read") from exc
        except (BotoCoreError, aiohttp.ClientError, OSError) as exc:
            raise StorageUnavailableError("The object cannot be read") from exc
        return response["ContentLength"], response["ETag"].strip('"'), response["LastModified"]

    async def stream(self, key: str, byte_range: ByteRange | None = None) -> AsyncGenerator[bytes]:
        """Stream an object or a byte range of it."""
        arguments: dict[str, Any] = {"Bucket": self.bucket, "Key": key}
        if byte_range is not None:
            end = "" if byte_range.end is None else str(byte_range.end)
            arguments["Range"] = f"bytes={byte_range.start}-{end}"
        try:
            response = await self._client.get_object(**arguments)
        except ClientError as exc:
            if _client_error_code(exc) in MISSING_CODES:
                raise ObjectNotFoundError("Object not found") from exc
            raise StorageUnavailableError("The object cannot be read") from exc
        except (BotoCoreError, aiohttp.ClientError, OSError) as exc:
            raise StorageUnavailableError("The object cannot be read") from exc
        body = response["Body"]
        try:
            async for chunk in body.iter_chunks(STREAM_CHUNK_BYTES):
                yield chunk
        finally:
            body.close()

    async def put(self, key: str, data: bytes, content_type: str) -> None:
        """Store a small object in one request."""
        try:
            await self._client.put_object(
                Bucket=self.bucket, Key=key, Body=data, ContentType=content_type
            )
        except (ClientError, BotoCoreError, aiohttp.ClientError, OSError) as exc:
            raise StorageUnavailableError("The object cannot be stored") from exc

    async def delete(self, key: str) -> None:
        """Delete an object; a missing object is not an error."""
        try:
            await self._client.delete_object(Bucket=self.bucket, Key=key)
        except (ClientError, BotoCoreError, aiohttp.ClientError, OSError) as exc:
            raise StorageUnavailableError("The object cannot be deleted") from exc

    async def create_multipart(self, key: str, content_type: str) -> str:
        """Start a multipart upload and return its id."""
        try:
            response = await self._client.create_multipart_upload(
                Bucket=self.bucket, Key=key, ContentType=content_type
            )
        except (ClientError, BotoCoreError, aiohttp.ClientError, OSError) as exc:
            raise StorageUnavailableError("The upload cannot be started") from exc
        return response["UploadId"]

    async def upload_part(self, key: str, upload_id: str, number: int, data: bytes) -> str:
        """Store one part and return its ETag."""
        try:
            response = await self._client.upload_part(
                Bucket=self.bucket, Key=key, UploadId=upload_id, PartNumber=number, Body=data
            )
        except ClientError as exc:
            if _client_error_code(exc) in MISSING_CODES:
                raise ObjectNotFoundError("Upload not found") from exc
            raise StorageUnavailableError("The part cannot be stored") from exc
        except (BotoCoreError, aiohttp.ClientError, OSError) as exc:
            raise StorageUnavailableError("The part cannot be stored") from exc
        return response["ETag"].strip('"')

    async def complete_multipart(
        self, key: str, upload_id: str, parts: Sequence[UploadedPart]
    ) -> None:
        """Assemble the parts into one object."""
        completed: list[CompletedPartTypeDef] = [
            {"PartNumber": part.number, "ETag": f'"{part.etag}"'} for part in parts
        ]
        try:
            await self._client.complete_multipart_upload(
                Bucket=self.bucket,
                Key=key,
                UploadId=upload_id,
                MultipartUpload={"Parts": completed},
            )
        except (ClientError, BotoCoreError, aiohttp.ClientError, OSError) as exc:
            raise StorageUnavailableError("The upload cannot be completed") from exc

    async def upload_file(
        self, key: str, file: BinaryIO, content_type: str, part_bytes: int = UPLOAD_PART_BYTES
    ) -> None:
        """Store an open file from its current position, in parts when it is large."""
        chunk = await asyncio.to_thread(file.read, part_bytes)
        if len(chunk) < part_bytes:
            await self.put(key, chunk, content_type)
            return
        upload_id = await self.create_multipart(key, content_type)
        parts: list[UploadedPart] = []
        try:
            while chunk:
                number = len(parts) + 1
                parts.append(
                    UploadedPart(number, await self.upload_part(key, upload_id, number, chunk))
                )
                chunk = await asyncio.to_thread(file.read, part_bytes)
            await self.complete_multipart(key, upload_id, parts)
        except BaseException:
            await self.abort_multipart(key, upload_id)
            raise

    async def put_stream(
        self,
        key: str,
        chunks: AsyncIterator[bytes],
        content_type: str,
        part_bytes: int = UPLOAD_PART_BYTES,
    ) -> None:
        """Store a stream, in parts when it is longer than one part."""
        buffer = bytearray()
        parts: list[UploadedPart] = []
        upload_id: str | None = None
        try:
            async for chunk in chunks:
                buffer += chunk
                while len(buffer) > part_bytes:
                    if upload_id is None:
                        upload_id = await self.create_multipart(key, content_type)
                    number, data = len(parts) + 1, bytes(buffer[:part_bytes])
                    del buffer[:part_bytes]
                    etag = await self.upload_part(key, upload_id, number, data)
                    parts.append(UploadedPart(number, etag))
            if upload_id is None:
                await self.put(key, bytes(buffer), content_type)
                return
            number = len(parts) + 1
            etag = await self.upload_part(key, upload_id, number, bytes(buffer))
            await self.complete_multipart(key, upload_id, [*parts, UploadedPart(number, etag)])
        except BaseException:
            if upload_id is not None:
                await self.abort_multipart(key, upload_id)
            raise

    async def abort_multipart(self, key: str, upload_id: str) -> None:
        """Abort an upload and free its parts; an unknown upload is not an error."""
        try:
            await self._client.abort_multipart_upload(
                Bucket=self.bucket, Key=key, UploadId=upload_id
            )
        except ClientError as exc:
            if _client_error_code(exc) not in MISSING_CODES:
                raise StorageUnavailableError("The upload cannot be aborted") from exc
        except (BotoCoreError, aiohttp.ClientError, OSError) as exc:
            raise StorageUnavailableError("The upload cannot be aborted") from exc


@asynccontextmanager
async def open_bucket(
    location: S3Location, *, guard_egress: bool = False, allow_private: bool = False
) -> AsyncIterator[S3Bucket]:
    """Open a client for a bucket; guarded clients connect only to allowed addresses."""
    connector_args: dict[str, Any] = {}
    if guard_egress:
        connector_args["resolver"] = GuardedResolver(allow_private=allow_private)
    config = AioConfig(
        connector_args=connector_args or None,
        signature_version="s3v4",
        s3={"addressing_style": "path" if location.path_style else "virtual"},
        connect_timeout=10,
        read_timeout=60,
        retries={"max_attempts": 3, "mode": "standard"},
        request_checksum_calculation="when_required",
        response_checksum_validation="when_required",
    )
    session = get_session()
    async with session.create_client(
        "s3",
        endpoint_url=location.endpoint,
        region_name=location.region,
        aws_access_key_id=location.access_key,
        aws_secret_access_key=location.secret_key,
        config=config,
    ) as client:
        yield S3Bucket(client, location.bucket)


class S3SourceReader:
    """Read-only access to the media objects under a prefix of an external bucket.

    Uploads that Framevory stores in the same bucket are not part of the source.
    """

    capabilities = Capabilities(list=True, read=True, write=False)

    def __init__(self, bucket: S3Bucket, prefix: str = "") -> None:
        self._bucket = bucket
        self._prefix = prefix

    async def check(self) -> None:
        """Verify that the bucket can be read."""
        await self._bucket.check()

    async def iter_objects(self, start_after: str | None = None) -> AsyncIterator[ObjectInfo]:
        """Yield media objects in key order."""
        start = self._prefix + start_after if start_after else None
        async for key, size, etag, modified in self._bucket.iter_keys(self._prefix, start):
            external_id = key[len(self._prefix) :]
            if key.startswith(UPLOAD_PREFIX) or not external_id or key.endswith("/"):
                continue
            if not media_type_for(external_id):
                continue
            yield ObjectInfo(
                external_id=external_id,
                name=external_id.rsplit("/", 1)[-1],
                size=size,
                version=etag,
                modified_at=modified,
            )

    async def stat(self, external_id: str) -> ObjectInfo:
        """Return the current size and version of one object."""
        size, etag, modified = await self._bucket.head(self._prefix + external_id)
        return ObjectInfo(
            external_id=external_id,
            name=external_id.rsplit("/", 1)[-1],
            size=size,
            version=etag,
            modified_at=modified,
        )

    def open_stream(
        self, external_id: str, byte_range: ByteRange | None = None
    ) -> AsyncIterator[bytes]:
        """Stream an object or a range of it."""
        return self._bucket.stream(self._prefix + external_id, byte_range)
