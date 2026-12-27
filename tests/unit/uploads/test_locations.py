from uuid import UUID

import pytest

from framevory.storage.ports import ObjectNotFoundError
from framevory.uploads.stores import UploadLocation, location_prefix

STORE = UUID("0190a000-0000-7000-8000-000000000001")
NAME = "0190a000-0000-7000-8000-000000000002"


@pytest.mark.parametrize("store_id", [None, STORE])
def test_a_location_survives_the_external_id(store_id: UUID | None) -> None:
    """The external id of an asset names the storage and the object."""
    location = UploadLocation(store_id, NAME)
    assert location.external_id == location_prefix(store_id) + NAME
    assert UploadLocation.parse(location.external_id) == location


@pytest.mark.parametrize("external_id", ["", "photo.jpg", "uploads/", f"stores/{STORE}"])
def test_other_external_ids_are_refused(external_id: str) -> None:
    """An external id of another kind of source is not a location of an upload."""
    with pytest.raises(ObjectNotFoundError):
        UploadLocation.parse(external_id)
