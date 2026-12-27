from contextlib import AsyncExitStack
from dataclasses import dataclass

import httpx
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from framevory.ai.wiring import AiServices, build_ai_services
from framevory.assets.favorites import FavoriteService
from framevory.assets.service import AssetService
from framevory.audit.service import AuditLog
from framevory.auth.admin import UserAdminService
from framevory.auth.oidc import OidcService
from framevory.auth.passwords import Passwords
from framevory.auth.service import AuthService
from framevory.auth.sessions import SessionService
from framevory.collections.service import CollectionService
from framevory.common.crypto import SecretBox
from framevory.common.ratelimit import FailureLimiter
from framevory.config.schema import FramevoryConfig
from framevory.config.secrets import SecretResolver
from framevory.config.urls import redis_url
from framevory.connectors.apps import ConnectorApps
from framevory.connectors.service import Connectors
from framevory.db.engine import create_engine, database_url, session_factory
from framevory.events.service import EventService
from framevory.exports.service import ExportService
from framevory.jobs.service import JobQueue
from framevory.media.duplicates import DuplicateService
from framevory.media.service import MediaService
from framevory.orgs.groups import GroupService
from framevory.orgs.invitations import InvitationService
from framevory.orgs.policies import PolicyService
from framevory.orgs.service import OrganizationService
from framevory.people.service import PeopleService
from framevory.provisioning.service import ProvisioningService
from framevory.provisioning.tokens import ServiceTokenService
from framevory.quotas.service import QuotaService
from framevory.search.assistant import AssistantService
from framevory.search.matching import SearchMatcher
from framevory.search.service import QueryEmbedder, SearchService
from framevory.search.settings import SearchSettingsEditor, SearchSettingsLoader
from framevory.shares.service import ShareService
from framevory.shares.session import ShareSessionCodec
from framevory.sources.connect import CloudConnectService
from framevory.sources.service import SourceService
from framevory.storage.managed import ManagedStore, open_managed_store
from framevory.system.setup import SetupService
from framevory.updates.host import button_available
from framevory.updates.service import UpdateService
from framevory.updates.settings import UpdateSettingsLoader
from framevory.uploads.service import UploadService
from framevory.uploads.storage import UploadStorageService
from framevory.uploads.stores import UploadStores


@dataclass(frozen=True)
class Services:
    """Process-wide resources shared by all requests."""

    config: FramevoryConfig
    engine: AsyncEngine
    session_factory: async_sessionmaker[AsyncSession]
    redis: Redis
    sessions: SessionService
    passwords: Passwords
    audit: AuditLog
    auth: AuthService
    organizations: OrganizationService
    invitations: InvitationService
    groups: GroupService
    setup: SetupService
    user_admin: UserAdminService
    oidc: OidcService
    http: httpx.AsyncClient
    managed: ManagedStore
    upload_stores: UploadStores
    jobs: JobQueue
    sources: SourceService
    connectors: Connectors
    connector_apps: ConnectorApps
    cloud_connect: CloudConnectService
    uploads: UploadService
    upload_storage: UploadStorageService
    assets: AssetService
    media: MediaService
    duplicates: DuplicateService
    ai: AiServices
    search: SearchService
    search_settings: SearchSettingsEditor
    matcher: SearchMatcher
    assistant: AssistantService
    policies: PolicyService
    favorites: FavoriteService
    collections: CollectionService
    events: EventService
    people: PeopleService
    shares: ShareService
    share_sessions: ShareSessionCodec
    quotas: QuotaService
    service_tokens: ServiceTokenService
    provisioning: ProvisioningService
    exports: ExportService
    updates: UpdateService
    stack: AsyncExitStack

    @property
    def secure_cookies(self) -> bool:
        """Mark cookies Secure when the instance is served over HTTPS."""
        return self.config.instance.public_url.scheme == "https"

    def public_link(self, path: str) -> str:
        """Build an absolute link to a page of the web application."""
        return str(self.config.instance.public_url).rstrip("/") + path

    async def close(self) -> None:
        """Release storage, database and Redis connections."""
        await self.stack.aclose()
        await self.http.aclose()
        await self.redis.aclose()
        await self.engine.dispose()


async def open_services(config: FramevoryConfig, secrets: SecretResolver) -> Services:
    """Create the shared resources from configuration and open managed storage."""
    stack = AsyncExitStack()
    managed = await stack.enter_async_context(open_managed_store(config.storage.managed, secrets))
    engine = create_engine(database_url(config.database, secrets))
    factory = session_factory(engine)
    redis = Redis.from_url(redis_url(config.redis, secrets))
    security = config.security
    sessions = SessionService(security)
    passwords = Passwords(security.min_password_length)
    audit = AuditLog(factory)
    limiter = FailureLimiter(redis, security.login_window_minutes * 60)
    auth = AuthService(security, sessions, passwords, limiter, audit)
    organizations = OrganizationService(audit)
    invitations = InvitationService(security, audit)
    http = httpx.AsyncClient(timeout=10.0, follow_redirects=False)
    master_key = secrets.resolve(security.secret_key_ref).get_secret_value().encode()
    box = SecretBox(master_key)
    jobs = JobQueue()
    connector_apps = ConnectorApps(config.connectors, secrets, box, factory, audit)
    connectors = Connectors(config.connectors, connector_apps, box, http, factory)
    upload_stores = UploadStores(config.storage, managed, box, factory)
    sources = SourceService(config.storage, box, upload_stores, jobs, audit, connectors)
    assets = AssetService(audit)
    quotas = QuotaService(audit)
    ai = build_ai_services(config.ai, secrets, box, factory, audit, redis, http, quotas)
    profiles = [settings.profile for settings in config.ai.embedding_profiles()]
    embedder = QueryEmbedder(ai.gateway, redis, config.search, profiles) if profiles else None
    search_settings = SearchSettingsLoader(config.search, editable=config.ai.editable)
    search = SearchService(config.search, embedder, search_settings)
    policies = PolicyService(audit)
    collections = CollectionService(assets, audit)
    events = EventService(assets, jobs, audit)
    share_limiter = FailureLimiter(redis, config.sharing.window_minutes * 60)
    return Services(
        config=config,
        engine=engine,
        session_factory=factory,
        redis=redis,
        sessions=sessions,
        passwords=passwords,
        audit=audit,
        auth=auth,
        organizations=organizations,
        invitations=invitations,
        groups=GroupService(audit),
        setup=SetupService(passwords, organizations, audit),
        user_admin=UserAdminService(auth, sessions, audit),
        oidc=OidcService(config.auth.oidc, secrets, redis, audit, http),
        http=http,
        managed=managed,
        upload_stores=upload_stores,
        jobs=jobs,
        sources=sources,
        connectors=connectors,
        connector_apps=connector_apps,
        cloud_connect=CloudConnectService(connectors, sources, redis),
        uploads=UploadService(config.storage, upload_stores, sources, jobs, quotas, audit),
        upload_storage=UploadStorageService(upload_stores, sources, jobs, audit),
        assets=assets,
        media=MediaService(assets, jobs, audit, profiles),
        duplicates=DuplicateService(audit),
        ai=ai,
        search=search,
        search_settings=SearchSettingsEditor(
            search_settings, ai.gateway, audit, embeddings=bool(profiles)
        ),
        matcher=SearchMatcher(
            config.search,
            config.media.description_language,
            factory,
            ai.gateway,
            redis,
            search,
            search_settings,
        ),
        assistant=AssistantService(config.search.assistant, ai.gateway, search),
        policies=policies,
        favorites=FavoriteService(assets),
        collections=collections,
        events=events,
        people=PeopleService(assets, policies, audit),
        shares=ShareService(
            config.sharing, assets, collections, events, policies, share_limiter, audit
        ),
        share_sessions=ShareSessionCodec(master_key),
        quotas=quotas,
        service_tokens=ServiceTokenService(audit),
        provisioning=ProvisioningService(invitations, quotas, jobs, audit),
        exports=ExportService(managed, jobs, audit),
        updates=UpdateService(
            UpdateSettingsLoader(config.updates), audit, button=button_available()
        ),
        stack=stack,
    )
