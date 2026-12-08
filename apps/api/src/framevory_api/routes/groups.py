from uuid import UUID

from fastapi import APIRouter, status

from framevory.orgs.models import Group
from framevory_api.deps import Db, Member, ServicesDep
from framevory_api.schemas import GroupOut, GroupWrite, UserSummary

router = APIRouter(prefix="/orgs/{org_id}/groups", tags=["groups"])


def _group_out(group: Group, member_count: int) -> GroupOut:
    """Describe a group."""
    return GroupOut(
        id=group.id, name=group.name, member_count=member_count, created_at=group.created_at
    )


@router.get("")
async def list_groups(access: Member, services: ServicesDep, db: Db) -> list[GroupOut]:
    """List the organization's groups."""
    rows = await services.groups.list_groups(db, access)
    return [_group_out(group, count) for group, count in rows]


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_group(body: GroupWrite, access: Member, services: ServicesDep, db: Db) -> GroupOut:
    """Create a group."""
    return _group_out(await services.groups.create(db, access, body.name), 0)


@router.patch("/{group_id}")
async def rename_group(
    group_id: UUID, body: GroupWrite, access: Member, services: ServicesDep, db: Db
) -> GroupOut:
    """Rename a group."""
    group = await services.groups.rename(db, access, group_id, body.name)
    members = await services.groups.members(db, access, group_id)
    return _group_out(group, len(members))


@router.delete("/{group_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_group(group_id: UUID, access: Member, services: ServicesDep, db: Db) -> None:
    """Delete a group."""
    await services.groups.delete(db, access, group_id)


@router.get("/{group_id}/members")
async def list_group_members(
    group_id: UUID, access: Member, services: ServicesDep, db: Db
) -> list[UserSummary]:
    """List the members of a group."""
    users = await services.groups.members(db, access, group_id)
    return [
        UserSummary(user_id=user.id, email=user.email, display_name=user.display_name)
        for user in users
    ]


@router.put("/{group_id}/members/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
async def add_group_member(
    group_id: UUID, user_id: UUID, access: Member, services: ServicesDep, db: Db
) -> None:
    """Put an organization member in a group."""
    await services.groups.add_member(db, access, group_id, user_id)


@router.delete("/{group_id}/members/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_group_member(
    group_id: UUID, user_id: UUID, access: Member, services: ServicesDep, db: Db
) -> None:
    """Take a member out of a group."""
    await services.groups.remove_member(db, access, group_id, user_id)
