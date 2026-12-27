from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import Field, StringConstraints

from framevory.collections.models import CollectionColor
from framevory.events.models import EventOrigin, EventStatus
from framevory.orgs.policies import Policies
from framevory.shares.models import ShareTarget
from framevory.sources.models import SourceKind
from framevory_api.schemas import ApiModel
from framevory_api.storage_schemas import MAX_SELECTED_ASSETS, AssetOut

Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
Text = Annotated[str, StringConstraints(strip_whitespace=True, max_length=2000)]
Reference = Annotated[str, StringConstraints(strip_whitespace=True, max_length=200)]


class PoliciesBody(ApiModel):
    """The organization rules for sharing, downloads and people tags."""

    sharing_enabled: bool
    share_password_required: bool
    share_max_days: int = Field(ge=1, le=365)
    viewer_downloads: bool
    people_tags_enabled: bool

    def domain(self) -> Policies:
        """Return the rules as the policy service takes them."""
        return Policies(**self.model_dump())

    @classmethod
    def of(cls, policies: Policies) -> "PoliciesBody":
        """Describe the rules of an organization."""
        return cls(
            sharing_enabled=policies.sharing_enabled,
            share_password_required=policies.share_password_required,
            share_max_days=policies.share_max_days,
            viewer_downloads=policies.viewer_downloads,
            people_tags_enabled=policies.people_tags_enabled,
        )


class CaptionBody(ApiModel):
    """A new human caption for the asset revision that the editor saw."""

    revision: int = Field(ge=1)
    caption: Text


class NamedRef(ApiModel):
    """The id and name of a related item."""

    id: UUID
    name: str


class CollectionWrite(ApiModel):
    """A new collection; without a color Framevory selects the least used one."""

    name: Name
    description: Text = ""
    color: CollectionColor | None = None
    asset_ids: list[UUID] = Field(default_factory=list, max_length=MAX_SELECTED_ASSETS)


class CollectionPatch(ApiModel):
    """Changes to a collection; missing fields stay as they are."""

    name: Name | None = None
    description: Text | None = None
    color: CollectionColor | None = None


class CollectionOut(ApiModel):
    """A collection with what the member may see of it."""

    id: UUID
    name: str
    description: str
    color: CollectionColor
    restricted: bool
    asset_count: int
    cover_urls: list[str]
    can_manage: bool
    created_at: datetime
    updated_at: datetime


class CollectionAccessBody(ApiModel):
    """Whether a collection is restricted and which groups may see it."""

    restricted: bool
    group_ids: list[UUID] = Field(default_factory=list, max_length=100)


class EventWrite(ApiModel):
    """The name and description of a new event."""

    name: Name
    description: Text = ""


class EventPatch(ApiModel):
    """Changes to an event; missing fields stay as they are."""

    name: Name | None = None
    description: Text | None = None


class EventConfirmBody(ApiModel):
    """An optional better name for a suggestion that becomes an event."""

    name: Name | None = None


class EventOut(ApiModel):
    """An event with what the member may see of it."""

    id: UUID
    name: str
    description: str
    status: EventStatus
    origin: EventOrigin
    starts_at: datetime | None
    ends_at: datetime | None
    asset_count: int
    cover_url: str | None
    can_delete: bool
    created_at: datetime


class PersonWrite(ApiModel):
    """A person of the directory; the reference is an optional employee directory key."""

    name: Name
    directory_ref: Reference | None = None


class PersonOut(ApiModel):
    """A person with the number of tagged assets the member may see."""

    id: UUID
    name: str
    directory_ref: str | None
    asset_count: int


class ShareCreate(ApiModel):
    """What to share, for how long, and with which protection."""

    target_type: ShareTarget
    target_id: UUID
    expires_in_days: int = Field(ge=1, le=365)
    password: str | None = Field(default=None, max_length=1024)
    allow_download: bool = False


class ShareOut(ApiModel):
    """A share link without its token."""

    id: UUID
    target_type: ShareTarget
    target_id: UUID
    target_name: str
    status: Literal["active", "expired", "revoked"]
    has_password: bool
    allow_download: bool
    expires_at: datetime
    revoked_at: datetime | None
    open_count: int
    last_opened_at: datetime | None
    created_by: UUID
    created_at: datetime


class ShareCreated(ShareOut):
    """A new share link; the address is shown once and never stored."""

    url: str


class ShareOpenBody(ApiModel):
    """The token from a share address and the password if the link has one."""

    token: str = Field(min_length=16, max_length=200)
    password: str | None = Field(default=None, max_length=1024)


class PublicShareOut(ApiModel):
    """What a share link opens, for people without an account."""

    target_type: ShareTarget
    name: str
    expires_at: datetime
    allow_download: bool


class PublicAssetOut(ApiModel):
    """An asset as people with a share link see it."""

    id: UUID
    name: str
    media_type: str | None
    width: int | None
    height: int | None
    duration_ms: int | None
    captured_at: datetime | None
    thumbnail_url: str | None
    preview_url: str | None
    proxy_url: str | None
    download_url: str | None


class PublicAssetPage(ApiModel):
    """A page of shared assets with the cursor for the next one."""

    items: list[PublicAssetOut]
    next_cursor: UUID | None


class SourceProblemOut(ApiModel):
    """A source that does not synchronize and the reason."""

    id: UUID
    kind: SourceKind
    name: str
    error_code: str | None


class HomeOut(ApiModel):
    """The start page of an organization: recent work and things that need attention."""

    recent: list[AssetOut]
    favorites: list[AssetOut]
    collections: list[CollectionOut]
    events: list[EventOut]
    suggestion_count: int
    failed_count: int
    source_problems: list[SourceProblemOut]
