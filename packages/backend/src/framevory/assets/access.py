from uuid import UUID

from sqlalchemy import ColumnElement, Select, exists, select, true
from sqlalchemy.orm import aliased
from sqlalchemy.orm.util import AliasedClass

from framevory.assets.models import Asset
from framevory.collections.models import Collection, CollectionAsset, CollectionGrant
from framevory.orgs.access import OrgAccess
from framevory.orgs.models import GroupMembership, Role
from framevory.sources.access import member_principals, upstream_source_ids, visible_source_ids
from framevory.sources.models import AssetPrincipal


def granted_collection_ids(access: OrgAccess) -> Select[UUID]:
    """Select the restricted collections that the member's groups may see."""
    return (
        select(CollectionGrant.collection_id)
        .join(
            GroupMembership,
            (GroupMembership.tenant_id == CollectionGrant.tenant_id)
            & (GroupMembership.group_id == CollectionGrant.group_id),
        )
        .where(
            CollectionGrant.tenant_id == access.tenant_id,
            GroupMembership.user_id == access.user_id,
        )
        .correlate(None)
    )


def collection_visible(access: OrgAccess) -> ColumnElement[bool]:
    """Return whether the member may see a collection; admins see every collection."""
    if access.role == Role.ADMIN:
        return true()
    return ~Collection.restricted | Collection.id.in_(granted_collection_ids(access))


def asset_visible(
    access: OrgAccess, asset: type[Asset] | AliasedClass[Asset] = Asset
) -> ColumnElement[bool]:
    """Return whether the member may see an asset: its source allows it and nothing denies it.

    A restricted collection hides its assets from members outside its groups; deny overrides.
    Files of cloud sources with upstream permissions need a principal that stands for the member.
    """
    visible = asset.source_id.in_(visible_source_ids(access))
    if access.role == Role.ADMIN:
        return visible
    # Aliases keep the subquery apart from collection tables in the outer query.
    link = aliased(CollectionAsset)
    restricted = aliased(Collection)
    hidden = exists().where(
        link.tenant_id == asset.tenant_id,
        link.asset_id == asset.id,
        restricted.tenant_id == link.tenant_id,
        restricted.id == link.collection_id,
        restricted.restricted,
        restricted.id.not_in(granted_collection_ids(access)),
    )
    upstream = exists().where(
        AssetPrincipal.tenant_id == asset.tenant_id,
        AssetPrincipal.asset_id == asset.id,
        AssetPrincipal.principal.in_(member_principals(access)),
    )
    return visible & ~hidden & (asset.source_id.not_in(upstream_source_ids(access)) | upstream)
