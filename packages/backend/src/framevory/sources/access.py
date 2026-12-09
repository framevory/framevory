from uuid import UUID

from sqlalchemy import CompoundSelect, Select, func, literal, select, union_all

from framevory.auth.models import User
from framevory.orgs.access import OrgAccess
from framevory.orgs.models import GroupMembership, Role
from framevory.sources.models import GroupPrincipal, Source, SourceAccess, SourceGrant

ANYONE = "anyone"
MAPPABLE_PRINCIPAL = r"(?i)^(group:(google_drive|microsoft):\S+|domain:[a-z0-9.-]+)$"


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


def member_principals(access: OrgAccess) -> CompoundSelect[str]:
    """Select the upstream principals that stand for a member: account, domain and groups."""
    email = func.lower(User.email)
    account = select(literal("email:") + email).where(User.id == access.user_id)
    domain = select(literal("domain:") + func.split_part(email, "@", 2)).where(
        User.id == access.user_id
    )
    groups = (
        select(GroupPrincipal.principal)
        .join(
            GroupMembership,
            (GroupMembership.tenant_id == GroupPrincipal.tenant_id)
            & (GroupMembership.group_id == GroupPrincipal.group_id),
        )
        .where(
            GroupPrincipal.tenant_id == access.tenant_id,
            GroupMembership.user_id == access.user_id,
        )
    )
    return union_all(account, domain, select(literal(ANYONE)), groups)


def upstream_source_ids(access: OrgAccess) -> Select[UUID]:
    """Select the sources whose files follow the permissions of their cloud drive."""
    return select(Source.id).where(Source.tenant_id == access.tenant_id, Source.upstream_acl)
