import hashlib
import json
import secrets
from dataclasses import asdict, dataclass
from uuid import UUID

from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from framevory.connectors.oauth import ConnectFailedError
from framevory.connectors.service import CloudSettings, Connectors
from framevory.orgs.access import OrgAccess, resolve_access
from framevory.orgs.models import Role
from framevory.sources.models import CLOUD_KINDS, Source, SourceAccess, SourceKind
from framevory.sources.service import CloudSharing, SourceService

FLOW_TTL_SECONDS = 600
FLOW_PREFIX = "fv:connect:flow:"


@dataclass(frozen=True)
class ConnectRequest:
    """What an admin asked to connect: provider, name, folder link and who sees it."""

    provider: SourceKind
    name: str
    folder_url: str
    access: SourceAccess
    group_ids: list[UUID]
    upstream_acl: bool


@dataclass(frozen=True)
class ConnectFlow:
    """Server-side state of one authorization, keyed by the hash of its state value."""

    tenant_id: str
    user_id: str
    provider: str
    verifier: str
    source_id: str | None = None
    name: str = ""
    folder_url: str = ""
    access: str = SourceAccess.ORGANIZATION
    group_ids: tuple[str, ...] = ()
    upstream_acl: bool = False


class CloudConnectService:
    """Connect and reconnect cloud sources through the provider's consent page."""

    def __init__(self, connectors: Connectors, sources: SourceService, redis: Redis) -> None:
        self._connectors = connectors
        self._sources = sources
        self._redis = redis

    async def start(
        self, db: AsyncSession, access: OrgAccess, request: ConnectRequest, redirect_uri: str
    ) -> str:
        """Check the request, keep it for ten minutes and return the provider consent URL."""
        access.require(Role.ADMIN)
        await self._connectors.provider(request.provider)
        await self._sources.check_new(db, access, request.name, request.group_ids)
        flow = ConnectFlow(
            tenant_id=str(access.tenant_id),
            user_id=str(access.user_id),
            provider=request.provider,
            verifier=secrets.token_urlsafe(48),
            name=request.name.strip(),
            folder_url=request.folder_url.strip(),
            access=request.access,
            group_ids=tuple(str(group_id) for group_id in request.group_ids),
            upstream_acl=request.upstream_acl,
        )
        return await self._begin(flow, redirect_uri)

    async def start_reconnect(
        self, db: AsyncSession, access: OrgAccess, source_id: UUID, redirect_uri: str
    ) -> str:
        """Return the consent URL that gets a new token for an existing cloud source."""
        access.require(Role.ADMIN)
        source = await self._sources.get(db, access, source_id)
        if source.kind not in CLOUD_KINDS:
            raise ConnectFailedError(
                "Only cloud sources can be reconnected", code="not_cloud_source"
            )
        await self._connectors.provider(source.kind)
        flow = ConnectFlow(
            tenant_id=str(access.tenant_id),
            user_id=str(access.user_id),
            provider=source.kind,
            verifier=secrets.token_urlsafe(48),
            source_id=str(source.id),
        )
        return await self._begin(flow, redirect_uri)

    async def take(self, state: str) -> ConnectFlow:
        """Return the flow of a state value and forget it, so that it works only once."""
        raw = await self._redis.getdel(_flow_key(state))
        if raw is None:
            raise ConnectFailedError("This authorization has expired; start again")
        return ConnectFlow(**json.loads(raw))

    @staticmethod
    async def access(db: AsyncSession, user_id: UUID, flow: ConnectFlow) -> OrgAccess:
        """Require the admin who started the flow, still an admin of the organization."""
        if not secrets.compare_digest(flow.user_id, str(user_id)):
            raise ConnectFailedError("This authorization was started by another user")
        access = await resolve_access(db, user_id, UUID(flow.tenant_id))
        access.require(Role.ADMIN)
        return access

    async def complete(
        self,
        db: AsyncSession,
        access: OrgAccess,
        flow: ConnectFlow,
        *,
        code: str,
        redirect_uri: str,
    ) -> Source:
        """Exchange the code with the flow's verifier, then create or reconnect the source."""
        provider = await self._connectors.provider(flow.provider)
        grant = await provider.oauth.exchange(
            code, redirect_uri=redirect_uri, verifier=flow.verifier
        )
        drive = self._connectors.granted_drive(provider, grant)
        refresh_token = grant.refresh_token or ""
        if flow.source_id is not None:
            return await self._sources.reconnect(
                db, access, UUID(flow.source_id), drive, refresh_token
            )
        account = await drive.account()
        folder = await drive.resolve_folder(flow.folder_url)
        settings = CloudSettings(
            account=account, root_id=folder.id, root_name=folder.name, drive_id=folder.drive_id
        )
        sharing = CloudSharing(
            access=SourceAccess(flow.access),
            group_ids=[UUID(group_id) for group_id in flow.group_ids],
            upstream_acl=flow.upstream_acl,
        )
        return await self._sources.create_cloud(
            db, access, SourceKind(flow.provider), flow.name, settings, refresh_token, sharing
        )

    async def _begin(self, flow: ConnectFlow, redirect_uri: str) -> str:
        """Store a flow under a new state value and build the consent URL."""
        state = secrets.token_urlsafe(32)
        await self._redis.set(_flow_key(state), json.dumps(asdict(flow)), ex=FLOW_TTL_SECONDS)
        provider = await self._connectors.provider(flow.provider)
        return provider.oauth.authorization_url(
            redirect_uri=redirect_uri, state=state, verifier=flow.verifier
        )


def _flow_key(state: str) -> str:
    """Return the Redis key of a state value without storing the value itself."""
    return FLOW_PREFIX + hashlib.sha256(state.encode("utf-8")).hexdigest()
