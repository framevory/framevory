from fastapi import APIRouter

from framevory_api.deps import Db, Member, ServicesDep
from framevory_api.library_schemas import PoliciesBody

router = APIRouter(prefix="/orgs/{org_id}/policies", tags=["policies"])


@router.get("")
async def get_policies(access: Member, services: ServicesDep, db: Db) -> PoliciesBody:
    """Return the organization rules for sharing, downloads and people tags."""
    return PoliciesBody.of(await services.policies.get(db, access.tenant_id))


@router.put("")
async def update_policies(
    body: PoliciesBody, access: Member, services: ServicesDep, db: Db
) -> PoliciesBody:
    """Replace the organization rules; admins only."""
    return PoliciesBody.of(await services.policies.update(db, access, body.domain()))
