from datetime import date, datetime
from decimal import Decimal
from typing import Annotated
from uuid import UUID

from pydantic import Field, StringConstraints

from framevory.quotas.models import UsageKind
from framevory_api.quota_schemas import QuotasIn, QuotaStatusOut
from framevory_api.schemas import ApiModel, Email

Slug = Annotated[str, StringConstraints(pattern=r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$")]


class ProvisionIn(ApiModel):
    """The organization a control plane wants; leave quotas out to keep the current limits."""

    name: str = Field(min_length=1, max_length=200)
    owner_email: str = Email
    quotas: QuotasIn | None = None


class ProvisionedOrganizationOut(ApiModel):
    """An organization as a control plane sees it."""

    id: UUID
    slug: str
    name: str
    created_at: datetime
    suspended_at: datetime | None
    deleted_at: datetime | None


class ProvisionOut(ApiModel):
    """The result of a provisioning call; the invitation link is shown only when created."""

    organization: ProvisionedOrganizationOut
    created: bool
    invitation_url: str | None


class OwnerInvitationIn(ApiModel):
    """The address that becomes an admin of the organization."""

    email: str = Email


class OwnerInvitationOut(ApiModel):
    """A one-time invitation link for the owner."""

    invitation_url: str
    expires_at: datetime


class OrganizationStateOut(ApiModel):
    """An organization with its member count, limits and use."""

    organization: ProvisionedOrganizationOut
    member_count: int
    quota: QuotaStatusOut


class UsageAmountOut(ApiModel):
    """A metered amount of one UTC day."""

    day: date
    kind: UsageKind
    quantity: int


class AiCostOut(ApiModel):
    """The priced AI cost of one UTC day in one currency."""

    day: date
    currency: str
    cost: Decimal


class DailyUsageOut(ApiModel):
    """Metered amounts and AI cost per UTC day, for billing."""

    since: date
    until: date
    amounts: list[UsageAmountOut]
    ai_cost: list[AiCostOut]
