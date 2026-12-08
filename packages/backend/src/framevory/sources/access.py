from uuid import UUID

from sqlalchemy import Select, select

from framevory.orgs.access import OrgAccess
from framevory.orgs.models import GroupMembership, Role
from framevory.sources.models import Source, SourceAccess, SourceGrant


def visible_source_ids(access: OrgAccess) -> Select[UUID]:
    """Select the sources whose assets a member may see; admins see every source."""
    statement = select(Source.id).where(Source.tenant_id == access.tenant_id)
    if access.role == Role.ADMIN:
        return statement
    granted = (
        select(SourceGrant.source_id)
        .join(
            GroupMembership,
            (GroupMembership.tenant_id == SourceGrant.tenant_id)
            & (GroupMembership.group_id == SourceGrant.group_id),
        )
        .where(SourceGrant.tenant_id == access.tenant_id, GroupMembership.user_id == access.user_id)
    )
    return statement.where((Source.access == SourceAccess.ORGANIZATION) | Source.id.in_(granted))
