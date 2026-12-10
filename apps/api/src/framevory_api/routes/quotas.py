from dataclasses import asdict
from uuid import UUID

from fastapi import APIRouter

from framevory.orgs.models import Role
from framevory.quotas.service import Quotas, QuotaStatus
from framevory_api.deps import Db, InstanceAdmin, Member, ServicesDep
from framevory_api.quota_schemas import MeterOut, QuotasIn, QuotasOut, QuotaStatusOut

router = APIRouter(tags=["quotas"])


def quota_status_out(status: QuotaStatus) -> QuotaStatusOut:
    """Build the response body of a quota status."""
    usage = status.usage
    return QuotaStatusOut(
        quotas=QuotasOut(**asdict(status.quotas)),
        period_start=usage.period_start,
        stored_bytes=usage.stored_bytes,
        reserved_bytes=usage.reserved_bytes,
        images=usage.images,
        video_seconds=usage.video_seconds,
        ai_cost=usage.ai_cost,
        meters=[
            MeterOut(
                name=meter.name,
                used=float(meter.used),
                limit=float(meter.limit),
                percent=meter.percent,
                state=meter.state,
            )
            for meter in status.meters
        ],
    )


@router.get("/admin/organizations/{organization_id}/quotas")
async def get_quotas(
    organization_id: UUID, admin: InstanceAdmin, services: ServicesDep, db: Db
) -> QuotaStatusOut:
    """Return the limits and the use of an organization."""
    return quota_status_out(await services.quotas.status(db, organization_id))


@router.put("/admin/organizations/{organization_id}/quotas")
async def set_quotas(
    organization_id: UUID,
    body: QuotasIn,
    admin: InstanceAdmin,
    services: ServicesDep,
    db: Db,
) -> QuotaStatusOut:
    """Replace the limits of an organization; null values remove a limit."""
    limits = Quotas(**body.model_dump())
    status = await services.quotas.set_quotas(db, admin.user_id, organization_id, limits)
    return quota_status_out(status)


@router.get("/orgs/{org_id}/usage")
async def org_usage(access: Member, services: ServicesDep, db: Db) -> QuotaStatusOut:
    """Return the organization's limits and use; admins only."""
    access.require(Role.ADMIN)
    return quota_status_out(await services.quotas.status(db, access.tenant_id))
