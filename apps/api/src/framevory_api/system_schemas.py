from datetime import datetime
from typing import Literal
from uuid import UUID

from framevory.ai.registry import AiTask, ProviderName
from framevory_api.schemas import ApiModel


class HealthCheckOut(ApiModel):
    """The result of one dependency check; errors are codes, never messages or secrets."""

    name: Literal["database", "redis", "storage"]
    status: Literal["ok", "failed"]
    latency_ms: int
    error_code: str | None


class AiRouteOut(ApiModel):
    """Whether the instance default of one AI task can run; read from the configuration only."""

    task: AiTask
    status: Literal["ready", "blocked", "not_configured"]
    provider: ProviderName | None
    model: str | None
    has_fallback: bool


class InstanceHealthOut(ApiModel):
    """The state of the services that the instance needs."""

    version: str
    checks: list[HealthCheckOut]
    ai: list[AiRouteOut]


class JobCountOut(ApiModel):
    """How many jobs of one kind are in one state, over every organization."""

    kind: str
    state: str
    count: int
    oldest_due: datetime | None


class FailedJobOut(ApiModel):
    """A job that stopped after its last attempt; it carries no payload or content."""

    id: UUID
    organization_id: UUID | None
    kind: str
    error_code: str | None
    attempt: int
    finished_at: datetime | None


class InstanceJobsOut(ApiModel):
    """Job counts and recent failures over every organization."""

    counts: list[JobCountOut]
    failed: list[FailedJobOut]
