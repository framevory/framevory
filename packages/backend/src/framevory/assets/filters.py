from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta
from enum import StrEnum
from uuid import UUID

from sqlalchemy import ColumnElement, exists, func

from framevory.assets.models import Asset, AssetStatus, Favorite
from framevory.collections.models import CollectionAsset
from framevory.events.models import EventAsset
from framevory.orgs.access import OrgAccess
from framevory.people.models import AssetPerson

SQUARE_TOLERANCE = 0.02


class MediaKind(StrEnum):
    """Broad kind of an asset."""

    IMAGE = "image"
    VIDEO = "video"


class Orientation(StrEnum):
    """Shape of a picture or video frame."""

    LANDSCAPE = "landscape"
    PORTRAIT = "portrait"
    SQUARE = "square"


class AssetSort(StrEnum):
    """Order of a list of assets; the date is the capture time or the best other date."""

    NEWEST = "newest"
    OLDEST = "oldest"
    DATE = "date"
    NAME = "name"


@dataclass(frozen=True)
class AssetFilters:
    """Typed filters; every filter narrows a list of assets."""

    media: MediaKind | None = None
    orientation: Orientation | None = None
    captured_from: date | None = None
    captured_to: date | None = None
    source_ids: tuple[UUID, ...] = ()
    collection_id: UUID | None = None
    event_id: UUID | None = None
    person_id: UUID | None = None
    favorites: bool = False

    @property
    def album(self) -> bool:
        """Return whether people put the assets together, for example in a collection."""
        return self.favorites or any((self.collection_id, self.event_id, self.person_id))

    def merged(self, explicit: "AssetFilters") -> "AssetFilters":
        """Return these filters with every value that the request sets replaced."""
        dates = explicit.captured_from is not None or explicit.captured_to is not None
        return AssetFilters(
            media=explicit.media or self.media,
            orientation=explicit.orientation or self.orientation,
            captured_from=explicit.captured_from if dates else self.captured_from,
            captured_to=explicit.captured_to if dates else self.captured_to,
            source_ids=explicit.source_ids or self.source_ids,
            collection_id=explicit.collection_id or self.collection_id,
            event_id=explicit.event_id or self.event_id,
            person_id=explicit.person_id or self.person_id,
            favorites=explicit.favorites or self.favorites,
        )


@dataclass(frozen=True)
class AssetSelection:
    """The assets of a list: filters, an optional status and the order."""

    filters: AssetFilters = field(default_factory=AssetFilters)
    status: AssetStatus | None = None
    sort: AssetSort = AssetSort.NEWEST


def asset_date() -> ColumnElement[datetime]:
    """Return the date of an asset: capture time, else file time, else when it was added."""
    return func.coalesce(Asset.captured_at, Asset.modified_at, Asset.created_at)


def _start_of(day: date) -> datetime:
    """Return midnight UTC at the start of a day."""
    return datetime.combine(day, time.min, UTC)


def filter_conditions(access: OrgAccess, filters: AssetFilters) -> list[ColumnElement[bool]]:
    """Return the conditions of the filters; the caller adds the authorization."""
    result: list[ColumnElement[bool]] = []
    if filters.media is not None:
        result.append(Asset.media_type.like(f"{filters.media}/%"))
    if filters.orientation is not None:
        tolerance = func.greatest(Asset.width, Asset.height) * SQUARE_TOLERANCE
        result.append(
            {
                Orientation.LANDSCAPE: Asset.width - Asset.height > tolerance,
                Orientation.PORTRAIT: Asset.height - Asset.width > tolerance,
                Orientation.SQUARE: func.abs(Asset.width - Asset.height) <= tolerance,
            }[filters.orientation]
        )
    if filters.captured_from is not None:
        result.append(asset_date() >= _start_of(filters.captured_from))
    if filters.captured_to is not None and filters.captured_to < date.max:
        result.append(asset_date() < _start_of(filters.captured_to + timedelta(days=1)))
    if filters.source_ids:
        result.append(Asset.source_id.in_(filters.source_ids))
    if filters.collection_id is not None:
        result.append(
            exists().where(
                CollectionAsset.tenant_id == Asset.tenant_id,
                CollectionAsset.asset_id == Asset.id,
                CollectionAsset.collection_id == filters.collection_id,
            )
        )
    if filters.event_id is not None:
        result.append(
            exists().where(
                EventAsset.tenant_id == Asset.tenant_id,
                EventAsset.asset_id == Asset.id,
                EventAsset.event_id == filters.event_id,
            )
        )
    if filters.person_id is not None:
        result.append(
            exists().where(
                AssetPerson.tenant_id == Asset.tenant_id,
                AssetPerson.asset_id == Asset.id,
                AssetPerson.person_id == filters.person_id,
            )
        )
    if filters.favorites:
        result.append(
            exists().where(
                Favorite.tenant_id == Asset.tenant_id,
                Favorite.asset_id == Asset.id,
                Favorite.user_id == access.user_id,
            )
        )
    return result
