from datetime import date
from typing import Annotated

from fastapi import APIRouter, Path, Query, Response, status

from framevory.orgs.models import Organization
from framevory.provisioning.service import ProvisionRequest
from framevory.quotas.models import UsageKind
from framevory.quotas.service import Quotas
from framevory_api.deps import Db, ProvisioningToken, ServicesDep
from framevory_api.provisioning_schemas import (
    AiCostOut,
    DailyUsageOut,
    OrganizationStateOut,
    OwnerInvitationIn,
    OwnerInvitationOut,
    ProvisionedOrganizationOut,
    ProvisionIn,
    ProvisionOut,
    Slug,
    UsageAmountOut,
)
from framevory_api.routes.quotas import quota_status_out

router = APIRouter(prefix="/provisioning", tags=["provisioning"])

SlugPath = Annotated[Slug, Path()]


def _organization(organization: Organization) -> ProvisionedOrganizationOut:
    """Describe an organization for a control plane."""
    return ProvisionedOrganizationOut.model_validate(organization, from_attributes=True)


@router.put(
    "/organizations/{slug}",
    responses={status.HTTP_201_CREATED: {"model": ProvisionOut}},
)
async def provision_organization(
    slug: SlugPath,
    body: ProvisionIn,
    token: ProvisioningToken,
    services: ServicesDep,
    db: Db,
    response: Response,
) -> ProvisionOut:
    """Create the organization once with an owner invitation, or update its name and limits."""
    quotas = Quotas(**body.quotas.model_dump()) if body.quotas is not None else None
    result = await services.provisioning.provision(
        db, token, slug, ProvisionRequest(body.name, body.owner_email, quotas)
    )
    if result.created:
        response.status_code = status.HTTP_201_CREATED
    link = (
        services.public_link(f"/invite#token={result.invitation.token}")
        if result.invitation is not None
        else None
    )
    return ProvisionOut(
        organization=_organization(result.organization),
        created=result.created,
        invitation_url=link,
    )


@router.get("/organizations/{slug}")
async def organization_state(
    slug: SlugPath, token: ProvisioningToken, services: ServicesDep, db: Db
) -> OrganizationStateOut:
    """Return the organization with its member count, limits and use."""
    state = await services.provisioning.state(db, slug)
    return OrganizationStateOut(
        organization=_organization(state.organization),
        member_count=state.member_count,
        quota=quota_status_out(state.quota),
    )


@router.get("/organizations/{slug}/usage")
async def organization_usage(
    slug: SlugPath,
    token: ProvisioningToken,
    services: ServicesDep,
    db: Db,
    since: Annotated[date, Query()],
    until: Annotated[date, Query()],
) -> DailyUsageOut:
    """Return metered amounts and priced AI cost per UTC day, both days included."""
    usage = await services.provisioning.daily_usage(db, slug, since, until)
    return DailyUsageOut(
        since=usage.since,
        until=usage.until,
        amounts=[
            UsageAmountOut(day=day, kind=UsageKind(kind), quantity=quantity)
            for day, kind, quantity in usage.amounts
        ],
        ai_cost=[
            AiCostOut(day=day, currency=currency, cost=cost)
            for day, currency, cost in usage.ai_cost
        ],
    )


@router.post("/organizations/{slug}/owner-invitation")
async def invite_owner(
    slug: SlugPath,
    body: OwnerInvitationIn,
    token: ProvisioningToken,
    services: ServicesDep,
    db: Db,
) -> OwnerInvitationOut:
    """Issue a new admin invitation; earlier pending invitations of the address end."""
    issued = await services.provisioning.invite_owner(db, token, slug, body.email)
    return OwnerInvitationOut(
        invitation_url=services.public_link(f"/invite#token={issued.token}"),
        expires_at=issued.invitation.expires_at,
    )


@router.post("/organizations/{slug}/suspend")
async def suspend_organization(
    slug: SlugPath, token: ProvisioningToken, services: ServicesDep, db: Db
) -> ProvisionedOrganizationOut:
    """Stop uploads, syncs, indexing, AI requests and new shares; members still read."""
    return _organization(await services.provisioning.suspend(db, token, slug))


@router.post("/organizations/{slug}/resume")
async def resume_organization(
    slug: SlugPath, token: ProvisioningToken, services: ServicesDep, db: Db
) -> ProvisionedOrganizationOut:
    """End a suspension and index again the files that it stopped."""
    return _organization(await services.provisioning.resume(db, token, slug))
