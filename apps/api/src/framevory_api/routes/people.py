from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query, status

from framevory.people.models import Person
from framevory_api.deps import Db, Member, ServicesDep
from framevory_api.library_schemas import PersonOut, PersonWrite
from framevory_api.routes.assets import asset_page
from framevory_api.storage_schemas import AssetPage

router = APIRouter(prefix="/orgs/{org_id}", tags=["people"])


def _person_out(person: Person, asset_count: int) -> PersonOut:
    """Describe a person."""
    return PersonOut(
        id=person.id, name=person.name, directory_ref=person.directory_ref, asset_count=asset_count
    )


@router.get("/people")
async def list_people(access: Member, services: ServicesDep, db: Db) -> list[PersonOut]:
    """List the people that members can tag by hand."""
    return [
        _person_out(item.person, item.asset_count)
        for item in await services.people.list_people(db, access)
    ]


@router.post("/people", status_code=status.HTTP_201_CREATED)
async def create_person(
    body: PersonWrite, access: Member, services: ServicesDep, db: Db
) -> PersonOut:
    """Add a person; admins only."""
    person = await services.people.create(db, access, body.name, body.directory_ref)
    return _person_out(person, 0)


@router.patch("/people/{person_id}")
async def update_person(
    person_id: UUID, body: PersonWrite, access: Member, services: ServicesDep, db: Db
) -> PersonOut:
    """Correct a person; admins only."""
    person = await services.people.update(db, access, person_id, body.name, body.directory_ref)
    summaries = await services.people.list_people(db, access)
    count = next((item.asset_count for item in summaries if item.person.id == person.id), 0)
    return _person_out(person, count)


@router.delete("/people/{person_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_person(person_id: UUID, access: Member, services: ServicesDep, db: Db) -> None:
    """Erase a person and all of their tags; admins only."""
    await services.people.delete(db, access, person_id)


@router.get("/people/{person_id}/assets")
async def list_person_assets(
    person_id: UUID,
    access: Member,
    services: ServicesDep,
    db: Db,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    cursor: UUID | None = None,
) -> AssetPage:
    """List the visible assets tagged with a person, newest first."""
    assets = await services.people.list_assets(
        db, access, person_id, limit=limit + 1, before=cursor
    )
    return await asset_page(db, access.tenant_id, assets, limit)


@router.put("/assets/{asset_id}/people/{person_id}", status_code=status.HTTP_204_NO_CONTENT)
async def tag_person(
    asset_id: UUID, person_id: UUID, access: Member, services: ServicesDep, db: Db
) -> None:
    """Tag a person in an asset by hand; editors and admins only."""
    await services.people.tag(db, access, asset_id, person_id)


@router.delete("/assets/{asset_id}/people/{person_id}", status_code=status.HTTP_204_NO_CONTENT)
async def untag_person(
    asset_id: UUID, person_id: UUID, access: Member, services: ServicesDep, db: Db
) -> None:
    """Remove a people tag from an asset; editors and admins only."""
    await services.people.untag(db, access, asset_id, person_id)
