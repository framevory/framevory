from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

_SET_CONTEXT = text(
    "SELECT set_config('app.user_id', :user_id, true),"
    " set_config('app.tenant_id', :tenant_id, true),"
    " set_config('app.instance_admin', :instance_admin, true)"
)
_SET_INVITATION = text("SELECT set_config('app.invitation_token_hash', :token_hash, true)")
_SET_WORKER = text("SELECT set_config('app.worker', 'on', true)")
_SET_SHARE = text("SELECT set_config('app.share_token_hash', :token_hash, true)")


async def set_request_context(
    session: AsyncSession,
    *,
    user_id: UUID | None = None,
    tenant_id: UUID | None = None,
    instance_admin: bool = False,
) -> None:
    """Set the transaction-local identity used by row-level security policies."""
    await session.execute(
        _SET_CONTEXT,
        {
            "user_id": str(user_id) if user_id else "",
            "tenant_id": str(tenant_id) if tenant_id else "",
            "instance_admin": "on" if instance_admin else "off",
        },
    )


async def allow_invitation_lookup(session: AsyncSession, token_hash: bytes) -> None:
    """Let the current transaction read the invitation that matches a token hash."""
    await session.execute(_SET_INVITATION, {"token_hash": token_hash.hex()})


async def set_worker_context(session: AsyncSession, tenant_id: UUID | None = None) -> None:
    """Let a background worker claim jobs and act for one organization in this transaction."""
    await set_request_context(session, tenant_id=tenant_id)
    await session.execute(_SET_WORKER)


async def allow_share_lookup(session: AsyncSession, token_hash: bytes) -> None:
    """Let the current transaction read the share that matches a token hash."""
    await session.execute(_SET_SHARE, {"token_hash": token_hash.hex()})
