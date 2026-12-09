import asyncio
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import timedelta
from uuid import UUID

from sqlalchemy import exists, select
from sqlalchemy.ext.asyncio import AsyncSession

from framevory.assets.models import Asset
from framevory.assets.service import AssetService
from framevory.audit.models import AuditResult
from framevory.audit.service import AuditEntry, AuditLog
from framevory.auth.passwords import Passwords
from framevory.auth.tokens import hash_token, new_token
from framevory.collections.models import Collection, CollectionAsset
from framevory.collections.service import CollectionService
from framevory.common.clock import utcnow
from framevory.common.errors import (
    AuthenticationError,
    DomainError,
    InvalidInputError,
    NotFoundError,
    PermissionDeniedError,
)
from framevory.common.ratelimit import FailureLimiter, limiter_key
from framevory.config.schema import SharingConfig
from framevory.db.context import allow_share_lookup, set_request_context
from framevory.events.models import Event, EventAsset, EventStatus
from framevory.events.service import EventService
from framevory.orgs.access import OrgAccess, resolve_access
from framevory.orgs.models import Role
from framevory.orgs.policies import Policies, PolicyService
from framevory.shares.models import Share, ShareTarget
from framevory.shares.session import ShareSession

SHARE_PASSWORD_MIN_LENGTH = 8


@dataclass(frozen=True)
class ShareRequest:
    """What a member wants to share and on which terms."""

    target_type: ShareTarget
    target_id: UUID
    expires_in_days: int
    password: str | None
    allow_download: bool


@dataclass(frozen=True)
class ShareSummary:
    """A share with the name of what it opens."""

    share: Share
    target_name: str


@dataclass(frozen=True)
class OpenShare:
    """A share that passed every check, with the access of the member who made it."""

    share: Share
    access: OrgAccess
    policies: Policies
    target_name: str

    @property
    def downloads(self) -> bool:
        """Tell whether people with the link may download originals."""
        return self.share.allow_download


def _unavailable() -> NotFoundError:
    """Return the one error for every unusable link, so it reveals nothing."""
    return NotFoundError("This link is not available", code="share_unavailable")


class ShareService:
    """Expiring links for people without an account; every request checks the link again."""

    def __init__(
        self,
        config: SharingConfig,
        assets: AssetService,
        collections: CollectionService,
        events: EventService,
        policies: PolicyService,
        limiter: FailureLimiter,
        audit: AuditLog,
    ) -> None:
        self._config = config
        self._assets = assets
        self._collections = collections
        self._events = events
        self._policies = policies
        self._limiter = limiter
        self._audit = audit
        self._passwords = Passwords(SHARE_PASSWORD_MIN_LENGTH)

    async def create(
        self, db: AsyncSession, access: OrgAccess, request: ShareRequest
    ) -> tuple[ShareSummary, str]:
        """Create a link to something the member may see; return it with its one-time token."""
        access.require(Role.EDITOR)
        policies = await self._policies.get(db, access.tenant_id)
        if not policies.sharing_enabled:
            raise PermissionDeniedError(
                "Sharing is turned off in this organization", code="sharing_disabled"
            )
        if not 1 <= request.expires_in_days <= policies.share_max_days:
            raise InvalidInputError(
                f"A link can last at most {policies.share_max_days} days", code="share_too_long"
            )
        if policies.share_password_required and not request.password:
            raise InvalidInputError(
                "This organization requires a password", code="password_required"
            )
        name = await self._target_name(db, access, request.target_type, request.target_id)
        password_hash = (
            await asyncio.to_thread(self._passwords.hash, request.password)
            if request.password
            else None
        )
        token = new_token()
        share = Share(
            tenant_id=access.tenant_id,
            created_by=access.user_id,
            target_type=request.target_type,
            asset_id=request.target_id if request.target_type == ShareTarget.ASSET else None,
            collection_id=(
                request.target_id if request.target_type == ShareTarget.COLLECTION else None
            ),
            event_id=request.target_id if request.target_type == ShareTarget.EVENT else None,
            token_hash=hash_token(token),
            password_hash=password_hash,
            allow_download=request.allow_download,
            expires_at=utcnow() + timedelta(days=request.expires_in_days),
        )
        db.add(share)
        await db.flush()
        await self._record(
            db,
            access.tenant_id,
            access.user_id,
            "share.create",
            share.id,
            {"target_type": share.target_type, "password": str(password_hash is not None)},
        )
        return ShareSummary(share, name), token

    async def list_shares(self, db: AsyncSession, access: OrgAccess) -> list[ShareSummary]:
        """Return the member's links, or every link of the organization for admins."""
        access.require(Role.EDITOR)
        statement = select(Share).where(Share.tenant_id == access.tenant_id)
        if access.role != Role.ADMIN:
            statement = statement.where(Share.created_by == access.user_id)
        shares = (await db.scalars(statement.order_by(Share.id.desc()))).all()
        names = await self._names(db, access.tenant_id, shares)
        return [ShareSummary(share, names.get(share.id, "")) for share in shares]

    async def revoke(self, db: AsyncSession, access: OrgAccess, share_id: UUID) -> ShareSummary:
        """Stop a link at once; its creator and admins only."""
        access.require(Role.EDITOR)
        share = await db.scalar(
            select(Share).where(Share.tenant_id == access.tenant_id, Share.id == share_id)
        )
        if share is None or (access.role != Role.ADMIN and share.created_by != access.user_id):
            raise NotFoundError("Share not found")
        if share.revoked_at is None:
            share.revoked_at = utcnow()
            share.revoked_by = access.user_id
            await self._record(db, access.tenant_id, access.user_id, "share.revoke", share.id)
        await db.flush()
        names = await self._names(db, access.tenant_id, [share])
        return ShareSummary(share, names.get(share.id, ""))

    async def open(
        self,
        db: AsyncSession,
        token: str,
        password: str | None,
        client_ip: str,
        current: ShareSession | None,
    ) -> OpenShare:
        """Check a link and its password; a browser that already opened it needs no password."""
        token_hash = hash_token(token)
        await allow_share_lookup(db, token_hash)
        share = await db.scalar(select(Share).where(Share.token_hash == token_hash))
        if share is None:
            raise _unavailable()
        opened = await self._usable(db, share)
        if share.password_hash and (current is None or current.share_id != share.id):
            limits = {
                limiter_key("share", str(share.id)): self._config.failures_per_share,
                limiter_key("share-ip", client_ip): self._config.failures_per_ip,
            }
            await self._limiter.ensure_allowed(limits)
            if not password:
                raise AuthenticationError(
                    "This link needs a password", code="share_password_required"
                )
            if not await asyncio.to_thread(self._passwords.verify, share.password_hash, password):
                await self._limiter.register_failure(list(limits))
                raise AuthenticationError(
                    "The password is not correct", code="share_password_invalid"
                )
        share.last_opened_at = utcnow()
        share.open_count += 1
        await self._record(db, share.tenant_id, None, "share.open", share.id)
        return opened

    async def resume(self, db: AsyncSession, session: ShareSession) -> OpenShare:
        """Check again a link that this browser opened before."""
        await set_request_context(db, tenant_id=session.tenant_id)
        share = await db.scalar(
            select(Share).where(Share.tenant_id == session.tenant_id, Share.id == session.share_id)
        )
        if share is None:
            raise _unavailable()
        return await self._usable(db, share)

    def session_for(self, opened: OpenShare) -> ShareSession:
        """Return a browser session for an opened link that ends no later than the link."""
        ends = utcnow() + timedelta(minutes=self._config.session_minutes)
        return ShareSession(
            opened.share.id, opened.share.tenant_id, min(ends, opened.share.expires_at)
        )

    async def list_assets(
        self, db: AsyncSession, opened: OpenShare, *, limit: int, before: UUID | None
    ) -> Sequence[Asset]:
        """Return the assets that a link opens, as its creator may see them now."""
        share, access = opened.share, opened.access
        if share.asset_id is not None:
            if before is not None:
                return []
            return [await self._assets.get(db, access, share.asset_id)]
        if share.collection_id is not None:
            return await self._collections.list_assets(
                db, access, share.collection_id, limit=limit, before=before
            )
        if share.event_id is not None:
            return await self._events.list_assets(
                db, access, share.event_id, limit=limit, before=before
            )
        return []

    async def asset(self, db: AsyncSession, opened: OpenShare, asset_id: UUID) -> Asset:
        """Return one asset of an opened link or raise not found."""
        share, access = opened.share, opened.access
        if share.asset_id is not None:
            member = share.asset_id == asset_id
        elif share.collection_id is not None:
            member = bool(
                await db.scalar(
                    select(
                        exists().where(
                            CollectionAsset.tenant_id == share.tenant_id,
                            CollectionAsset.collection_id == share.collection_id,
                            CollectionAsset.asset_id == asset_id,
                        )
                    )
                )
            )
        else:
            member = bool(
                await db.scalar(
                    select(
                        exists().where(
                            EventAsset.tenant_id == share.tenant_id,
                            EventAsset.event_id == share.event_id,
                            EventAsset.asset_id == asset_id,
                        )
                    )
                )
            )
        if not member:
            raise NotFoundError("Asset not found")
        return await self._assets.get(db, access, asset_id)

    async def _usable(self, db: AsyncSession, share: Share) -> OpenShare:
        """Check revocation, expiry, policy, the creator's role and that the target is visible."""
        if share.revoked_at is not None or share.expires_at <= utcnow():
            raise _unavailable()
        await set_request_context(db, user_id=share.created_by, tenant_id=share.tenant_id)
        try:
            access = await resolve_access(db, share.created_by, share.tenant_id)
            access.require(Role.EDITOR)
            policies = await self._policies.get(db, share.tenant_id)
            if not policies.sharing_enabled:
                raise _unavailable()
            target_id = share.asset_id or share.collection_id or share.event_id
            if target_id is None:
                raise _unavailable()
            name = await self._target_name(db, access, ShareTarget(share.target_type), target_id)
        except DomainError as exc:
            raise _unavailable() from exc
        return OpenShare(share, access, policies, name)

    async def _target_name(
        self, db: AsyncSession, access: OrgAccess, target_type: ShareTarget, target_id: UUID
    ) -> str:
        """Return the name of a target the member may see, or raise not found."""
        if target_type == ShareTarget.ASSET:
            return (await self._assets.get(db, access, target_id)).name
        if target_type == ShareTarget.COLLECTION:
            return (await self._collections.get(db, access, target_id)).name
        event = await self._events.get(db, access, target_id)
        if event.status != EventStatus.CONFIRMED:
            raise NotFoundError("Event not found")
        return event.name

    @staticmethod
    async def _names(db: AsyncSession, tenant_id: UUID, shares: Sequence[Share]) -> dict[UUID, str]:
        """Return the target name of each share."""
        ids = [share.id for share in shares]
        statements = (
            select(Share.id, Asset.name).join(
                Asset, (Asset.tenant_id == Share.tenant_id) & (Asset.id == Share.asset_id)
            ),
            select(Share.id, Collection.name).join(
                Collection,
                (Collection.tenant_id == Share.tenant_id) & (Collection.id == Share.collection_id),
            ),
            select(Share.id, Event.name).join(
                Event, (Event.tenant_id == Share.tenant_id) & (Event.id == Share.event_id)
            ),
        )
        names: dict[UUID, str] = {}
        for statement in statements:
            rows = await db.execute(
                statement.where(Share.tenant_id == tenant_id, Share.id.in_(ids))
            )
            names.update(dict(rows.tuples().all()))
        return names

    async def _record(
        self,
        db: AsyncSession,
        tenant_id: UUID,
        actor: UUID | None,
        action: str,
        share_id: UUID,
        details: dict[str, str] | None = None,
    ) -> None:
        """Audit a share change or use, without the token."""
        await self._audit.record(
            db,
            AuditEntry(
                action,
                AuditResult.SUCCESS,
                tenant_id=tenant_id,
                actor_user_id=actor,
                target_type="share",
                target_id=str(share_id),
                details=details or {},
            ),
        )
