from collections.abc import Sequence
from dataclasses import dataclass, field
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from framevory.audit.models import AuditEvent, AuditResult
from framevory.common.context import request_id_var
from framevory.db.context import set_request_context


@dataclass(frozen=True)
class AuditEntry:
    """What to record; details must never contain content or credentials."""

    action: str
    result: AuditResult
    tenant_id: UUID | None = None
    actor_user_id: UUID | None = None
    target_type: str | None = None
    target_id: str | None = None
    details: dict[str, str] = field(default_factory=dict)


class AuditLog:
    """Write audit events inside the caller's transaction or in a separate one."""

    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._session_factory = session_factory

    async def record(self, db: AsyncSession, entry: AuditEntry) -> None:
        """Add an event that commits or rolls back with the caller's transaction."""
        db.add(_to_event(entry))

    async def record_now(self, entry: AuditEntry) -> None:
        """Commit an event immediately, for denials and failures that roll back."""
        async with self._session_factory() as db, db.begin():
            await set_request_context(db, user_id=entry.actor_user_id, tenant_id=entry.tenant_id)
            db.add(_to_event(entry))

    async def list_for_tenant(
        self, db: AsyncSession, tenant_id: UUID | None, *, limit: int, before: UUID | None = None
    ) -> Sequence[AuditEvent]:
        """Return a tenant's events, or instance events for None, newest first before a cursor."""
        scope = (
            AuditEvent.tenant_id.is_(None)
            if tenant_id is None
            else AuditEvent.tenant_id == tenant_id
        )
        statement = select(AuditEvent).where(scope).order_by(AuditEvent.id.desc()).limit(limit)
        if before is not None:
            statement = statement.where(AuditEvent.id < before)
        return (await db.scalars(statement)).all()


def _to_event(entry: AuditEntry) -> AuditEvent:
    """Convert an entry into a persistent event with the current request id."""
    return AuditEvent(
        tenant_id=entry.tenant_id,
        actor_user_id=entry.actor_user_id,
        action=entry.action,
        target_type=entry.target_type,
        target_id=entry.target_id,
        result=entry.result,
        request_id=request_id_var.get(),
        details=dict(entry.details),
    )
