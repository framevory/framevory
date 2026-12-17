from dataclasses import asdict, dataclass
from uuid import UUID

from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from framevory.audit.models import AuditResult
from framevory.audit.service import AuditEntry, AuditLog
from framevory.common.clock import utcnow
from framevory.common.errors import PermissionDeniedError
from framevory.orgs.access import OrgAccess
from framevory.orgs.models import OrgPolicy, Role


@dataclass(frozen=True)
class Policies:
    """The organization rules for sharing, downloads and people tags."""

    sharing_enabled: bool = True
    share_password_required: bool = True
    share_max_days: int = 30
    viewer_downloads: bool = True
    people_tags_enabled: bool = False

    def require_download(self, access: OrgAccess) -> None:
        """Refuse original downloads to viewers when the organization turned them off."""
        if access.role == Role.VIEWER and not self.viewer_downloads:
            raise PermissionDeniedError(
                "Downloads are turned off for viewers", code="downloads_disabled"
            )


class PolicyService:
    """Read and change the rules of an organization; a missing row means the defaults."""

    def __init__(self, audit: AuditLog) -> None:
        self._audit = audit

    @staticmethod
    async def get(db: AsyncSession, tenant_id: UUID) -> Policies:
        """Return the organization's rules."""
        row = await db.get(OrgPolicy, tenant_id)
        if row is None:
            return Policies()
        return Policies(
            sharing_enabled=row.sharing_enabled,
            share_password_required=row.share_password_required,
            share_max_days=row.share_max_days,
            viewer_downloads=row.viewer_downloads,
            people_tags_enabled=row.people_tags_enabled,
        )

    async def update(self, db: AsyncSession, access: OrgAccess, policies: Policies) -> Policies:
        """Replace the organization's rules; admins only."""
        access.require(Role.ADMIN)
        values = {**asdict(policies), "updated_by": access.user_id, "updated_at": utcnow()}
        statement = insert(OrgPolicy).values(tenant_id=access.tenant_id, **values)
        await db.execute(
            statement.on_conflict_do_update(index_elements=[OrgPolicy.tenant_id], set_=values)
        )
        await self._audit.record(
            db,
            AuditEntry(
                "policy.update",
                AuditResult.SUCCESS,
                tenant_id=access.tenant_id,
                actor_user_id=access.user_id,
                target_type="organization",
                target_id=str(access.tenant_id),
                details={key: str(value) for key, value in asdict(policies).items()},
            ),
        )
        return policies
