from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query

from framevory.orgs.models import Role
from framevory_api.deps import Db, Member, ServicesDep
from framevory_api.schemas import AuditEventOut, AuditPage
from framevory_api.services import Services

router = APIRouter(tags=["audit"])


async def audit_page(
    db: Db, services: Services, tenant_id: UUID | None, limit: int, cursor: UUID | None
) -> AuditPage:
    """Return a page of the events of an organization, or of the instance for None."""
    events = await services.audit.list_for_tenant(db, tenant_id, limit=limit + 1, before=cursor)
    page = events[:limit]
    names = await services.audit.actor_names(db, tenant_id, page)
    return AuditPage(
        items=[
            AuditEventOut(
                id=event.id,
                actor_user_id=event.actor_user_id,
                actor_name=names.get(event.actor_user_id) if event.actor_user_id else None,
                action=event.action,
                target_type=event.target_type,
                target_id=event.target_id,
                result=event.result,
                request_id=event.request_id,
                details=event.details,
                created_at=event.created_at,
            )
            for event in page
        ],
        next_cursor=page[-1].id if len(events) > limit else None,
    )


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
    return await audit_page(db, services, access.tenant_id, limit, cursor)
