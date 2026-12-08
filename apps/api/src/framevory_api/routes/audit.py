from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query

from framevory.orgs.models import Role
from framevory_api.deps import Db, Member, ServicesDep
from framevory_api.schemas import AuditEventOut, AuditPage

router = APIRouter(tags=["audit"])


@router.get("/orgs/{org_id}/audit")
async def list_audit_events(
    access: Member,
    services: ServicesDep,
    db: Db,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    cursor: UUID | None = None,
) -> AuditPage:
    """List the organization's audit events, newest first; admins only."""
    access.require(Role.ADMIN)
    events = await services.audit.list_for_tenant(
        db, access.tenant_id, limit=limit + 1, before=cursor
    )
    page = events[:limit]
    return AuditPage(
        items=[AuditEventOut.model_validate(event, from_attributes=True) for event in page],
        next_cursor=page[-1].id if len(events) > limit else None,
    )
