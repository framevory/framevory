from datetime import date, datetime
from enum import StrEnum
from typing import Annotated, Any, Literal, Self
from uuid import UUID

from pydantic import AnyHttpUrl, BeforeValidator, Field, SecretStr, model_validator

from framevory.assets.filters import (
    AssetFilters,
    AssetSelection,
    AssetSort,
    MediaKind,
    Orientation,
)
from framevory.assets.models import AssetStatus
from framevory.collections.models import CollectionColor
from framevory.config.schema import BucketName, EntraTenant
from framevory.connectors.apps import AppOrigin
from framevory.jobs.models import JobState
from framevory.sources.models import SourceAccess, SourceKind, SourceStatus
from framevory.uploads.models import UploadStatus
from framevory_api.schemas import ApiModel

MAX_SELECTED_ASSETS = 200

SourceName = Field(min_length=1, max_length=200)
GroupIds: Any = Field(default_factory=list, max_length=100)


class SourcePermissions(StrEnum):
    """Whether upstream file permissions or only the source access decide who sees files."""

    UPSTREAM = "upstream"
    SOURCE = "source"


class LocalRootOut(ApiModel):
    """A server folder that the organization may add as a source."""

    id: str
    display_name: str


class LocalSourceCreate(ApiModel):
    """A read-only folder inside a configured local root."""

    kind: Literal["local"]
    name: str = SourceName
    root_id: str = Field(min_length=1, max_length=63)
    subpath: str = Field(default="", max_length=4096)
    access: SourceAccess = SourceAccess.ORGANIZATION
    group_ids: list[UUID] = GroupIds


class S3SourceCreate(ApiModel):
    """An external S3-compatible bucket that Framevory only reads."""

    kind: Literal["s3"]
    name: str = SourceName
    endpoint: AnyHttpUrl
    region: str = Field(default="us-east-1", min_length=1, max_length=64)
    bucket: BucketName
    prefix: str = Field(default="", max_length=1024)
    path_style: bool = True
    access_key: str = Field(min_length=1, max_length=256)
    secret_key: str = Field(min_length=1, max_length=256)
    access: SourceAccess = SourceAccess.ORGANIZATION
    group_ids: list[UUID] = GroupIds


SourceCreate = Annotated[LocalSourceCreate | S3SourceCreate, Field(discriminator="kind")]


class ConnectorOut(ApiModel):
    """A cloud provider and whether this instance has an app to connect to it."""

    provider: SourceKind
    configured: bool


CloudProvider = Literal["google_drive", "microsoft"]


class ConnectorAppIn(ApiModel):
    """The OAuth app of a provider; without a secret the stored one stays."""

    client_id: str = Field(min_length=1, max_length=255)
    client_secret: SecretStr | None = Field(default=None, min_length=1, max_length=4096)
    tenant: EntraTenant | None = None


class ConnectorAppOut(ApiModel):
    """The OAuth app of a provider without its secret; origin is null without an app."""

    provider: SourceKind
    origin: AppOrigin | None
    client_id: str | None
    tenant: str | None


class ConnectorAppsOut(ApiModel):
    """The apps of all providers and the redirect address to register in each one."""

    redirect_uri: str
    apps: list[ConnectorAppOut]


class CloudConnect(ApiModel):
    """A cloud folder to connect once the admin grants read access."""

    provider: CloudProvider
    name: str = SourceName
    folder_url: str = Field(min_length=1, max_length=2048)
    access: SourceAccess = SourceAccess.ORGANIZATION
    group_ids: list[UUID] = GroupIds
    permissions: SourcePermissions = SourcePermissions.UPSTREAM


class SourcePrincipalOut(ApiModel):
    """An upstream group or domain of a cloud source and the groups mapped to it."""

    principal: str
    files: int
    group_ids: list[UUID]


class AuthorizeOut(ApiModel):
    """The provider page where the admin grants read access."""

    authorize_url: str


class SourceUpdate(ApiModel):
    """Changes to a source; omitted fields stay as they are."""

    name: str | None = Field(default=None, min_length=1, max_length=200)
    access: SourceAccess | None = None
    group_ids: list[UUID] | None = Field(default=None, max_length=100)
    paused: bool | None = None
    permissions: SourcePermissions | None = None
    access_key: str | None = Field(default=None, min_length=1, max_length=256)
    secret_key: str | None = Field(default=None, min_length=1, max_length=256)

    @model_validator(mode="after")
    def check_key_pair(self) -> "SourceUpdate":
        """Require both keys or neither."""
        if (self.access_key is None) != (self.secret_key is None):
            raise ValueError("access_key and secret_key must be given together")
        return self


class SourceOut(ApiModel):
    """A source without its credentials."""

    id: UUID
    kind: SourceKind
    name: str
    settings: dict[str, Any]
    access: SourceAccess
    group_ids: list[UUID]
    permissions: SourcePermissions
    status: SourceStatus
    last_error_code: str | None
    last_sync_at: datetime | None
    created_at: datetime


class CollectionRef(ApiModel):
    """The name and color of a collection that contains an asset."""

    id: UUID
    name: str
    color: CollectionColor


class AssetOut(ApiModel):
    """An asset record."""

    id: UUID
    source_id: UUID
    name: str
    media_type: str | None
    size: int
    sha256: str | None
    status: AssetStatus
    error_code: str | None
    width: int | None
    height: int | None
    duration_ms: int | None
    captured_at: datetime | None
    thumbnail_url: str | None
    preview_url: str | None
    proxy_url: str | None
    collections: list[CollectionRef]
    modified_at: datetime | None
    created_at: datetime
    updated_at: datetime


class AssetPage(ApiModel):
    """A page of assets with the cursor for the next one."""

    items: list[AssetOut]
    next_cursor: UUID | None


class CapturedRange(ApiModel):
    """The first and the last day of an asset date, both optional."""

    captured_from: date | None = None
    captured_to: date | None = None

    @model_validator(mode="after")
    def _check_dates(self) -> Self:
        """Refuse a date range that ends before it starts."""
        if self.captured_from and self.captured_to and self.captured_from > self.captured_to:
            raise ValueError("captured_from must not be after captured_to")
        return self


class AssetSelectionQuery(CapturedRange):
    """The files of a library list and their order; dates are inclusive UTC days."""

    media: MediaKind | None = None
    orientation: Orientation | None = None
    source_id: UUID | None = None
    collection_id: UUID | None = None
    event_id: UUID | None = None
    person_id: UUID | None = None
    favorites: bool = False
    status: AssetStatus | None = None
    sort: AssetSort = AssetSort.NEWEST

    def domain(self) -> AssetSelection:
        """Return the selection as the asset service takes it."""
        filters = AssetFilters(
            media=self.media,
            orientation=self.orientation,
            captured_from=self.captured_from,
            captured_to=self.captured_to,
            source_ids=(self.source_id,) if self.source_id else (),
            collection_id=self.collection_id,
            event_id=self.event_id,
            person_id=self.person_id,
            favorites=self.favorites,
        )
        return AssetSelection(filters, self.status, self.sort)


class AssetListQuery(AssetSelectionQuery):
    """A page of a library list; the cursor is the last file of the page before."""

    limit: int = Field(default=50, ge=1, le=200)
    cursor: UUID | None = None


def _split_ids(value: object) -> object:
    """Split ids that one query parameter joins with commas."""
    if not isinstance(value, list):
        return value
    return [part for item in value for part in str(item).split(",")]


AssetIds = Annotated[list[UUID], Field(min_length=1, max_length=MAX_SELECTED_ASSETS)]
JoinedAssetIds = Annotated[AssetIds, BeforeValidator(_split_ids)]


class AssetIdsBody(ApiModel):
    """The assets that one action changes together."""

    asset_ids: AssetIds


class AssetCountOut(ApiModel):
    """The number of files in a library list."""

    count: int


class AssetNeighborsOut(ApiModel):
    """The files before and after a file in a library list."""

    previous: UUID | None
    next: UUID | None


class UploadStorageType(StrEnum):
    """Whether uploads go to the storage of the instance or to a bucket of the organization."""

    INTERNAL = "internal"
    EXTERNAL = "external"


class UploadStorageOut(ApiModel):
    """The storage of new uploads; `files_elsewhere` counts the uploads in another storage."""

    type: UploadStorageType
    endpoint: str | None
    region: str | None
    bucket: str | None
    path_style: bool | None
    files_elsewhere: int
    external_files: int
    moving: bool


class UploadBucketIn(ApiModel):
    """An S3 bucket for uploads; omitted keys keep the stored keys of the same bucket."""

    endpoint: AnyHttpUrl
    region: str = Field(default="us-east-1", min_length=1, max_length=64)
    bucket: BucketName
    path_style: bool = True
    access_key: str | None = Field(default=None, min_length=1, max_length=256)
    secret_key: str | None = Field(default=None, min_length=1, max_length=256)

    @model_validator(mode="after")
    def check_key_pair(self) -> "UploadBucketIn":
        """Require both keys or neither."""
        if (self.access_key is None) != (self.secret_key is None):
            raise ValueError("access_key and secret_key must be given together")
        return self


class UploadBucketReport(ApiModel):
    """The result of a bucket test: files that can move and files that the bucket holds."""

    movable_files: int
    existing_files: int
    existing_more: bool
    already_source: bool


class ExistingFilesIn(ApiModel):
    """Add the photos that the bucket already holds as a read-only source."""

    access: SourceAccess = SourceAccess.ORGANIZATION
    group_ids: list[UUID] = GroupIds


class InternalStorageIn(ApiModel):
    """Send new uploads to the storage of the instance."""

    type: Literal["internal"]
    move_uploads: bool = False


class ExternalStorageIn(UploadBucketIn):
    """Send new uploads to an S3 bucket of the organization."""

    type: Literal["external"]
    move_uploads: bool = False
    add_existing: ExistingFilesIn | None = None


UploadStorageIn = Annotated[InternalStorageIn | ExternalStorageIn, Field(discriminator="type")]


class UploadCreate(ApiModel):
    """A file the client is about to send."""

    name: str = Field(min_length=1, max_length=1024)
    size: int = Field(ge=1)
    media_type: str = Field(min_length=1, max_length=127)
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    idempotency_key: str = Field(min_length=8, max_length=128, pattern=r"^[A-Za-z0-9_-]+$")


class UploadOut(ApiModel):
    """State of an upload and the parts the server holds."""

    id: UUID
    name: str
    size: int
    part_size: int
    part_count: int
    status: UploadStatus
    error_code: str | None
    asset_id: UUID | None
    expires_at: datetime
    received_parts: list[int]


class UploadRecordOut(ApiModel):
    """An upload in the member's history; the asset is set while the member can open it."""

    id: UUID
    name: str
    size: int
    status: UploadStatus
    error_code: str | None
    asset_id: UUID | None
    created_at: datetime


class UploadPage(ApiModel):
    """A page of the member's uploads with the cursor for the next one."""

    items: list[UploadRecordOut]
    next_cursor: UUID | None


class UploadPartOut(ApiModel):
    """A part the server stored."""

    number: int
    size: int


class JobOut(ApiModel):
    """A background job of the organization."""

    id: UUID
    kind: str
    state: JobState
    attempt: int
    max_attempts: int
    error_code: str | None
    created_at: datetime
    updated_at: datetime
    finished_at: datetime | None


class JobPage(ApiModel):
    """A page of jobs with the cursor for the next one."""

    items: list[JobOut]
    next_cursor: UUID | None
