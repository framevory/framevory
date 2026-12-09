from datetime import datetime
from uuid import UUID

from framevory.media.models import DuplicateKind
from framevory_api.library_schemas import NamedRef
from framevory_api.schemas import ApiModel
from framevory_api.storage_schemas import AssetOut


class DescriptionOut(ApiModel):
    """What the vision provider saw in an asset; model output, shown as plain text."""

    description: str
    objects: list[str]
    actions: list[str]
    tags: list[str]
    colors: list[str]
    setting: str | None
    visible_text: list[str]
    uncertainty: list[str]
    language: str
    provider: str
    model: str
    prompt_version: str
    created_at: datetime
    updated_at: datetime


class AssetDetailOut(AssetOut):
    """An asset with its metadata and description."""

    orientation: int | None
    latitude: float | None
    longitude: float | None
    indexed_at: datetime | None
    description: DescriptionOut | None
    caption: str | None
    caption_at: datetime | None
    revision: int
    favorite: bool
    download_allowed: bool
    collections: list[NamedRef]
    events: list[NamedRef]
    people: list[NamedRef]


class DuplicateOut(ApiModel):
    """Two assets that may be the same picture."""

    id: UUID
    kind: DuplicateKind
    distance: int
    first: AssetOut
    second: AssetOut
    created_at: datetime


class DuplicatePage(ApiModel):
    """A page of duplicate candidates with the cursor for the next one."""

    items: list[DuplicateOut]
    next_cursor: UUID | None
