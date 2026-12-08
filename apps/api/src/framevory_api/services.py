from dataclasses import dataclass

import httpx
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from framevory.audit.service import AuditLog
from framevory.auth.admin import UserAdminService
from framevory.auth.oidc import OidcService
from framevory.auth.passwords import Passwords
from framevory.auth.service import AuthService
from framevory.auth.sessions import SessionService
from framevory.common.ratelimit import FailureLimiter
from framevory.config.schema import FramevoryConfig
from framevory.config.secrets import SecretResolver
from framevory.config.urls import redis_url
from framevory.db.engine import create_engine, database_url, session_factory
from framevory.orgs.groups import GroupService
from framevory.orgs.invitations import InvitationService
from framevory.orgs.service import OrganizationService
from framevory.system.setup import SetupService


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

    @property
    def secure_cookies(self) -> bool:
        """Mark cookies Secure when the instance is served over HTTPS."""
        return self.config.instance.public_url.scheme == "https"

    def public_link(self, path: str) -> str:
        """Build an absolute link to a page of the web application."""
        return str(self.config.instance.public_url).rstrip("/") + path

    async def close(self) -> None:
        """Release database and Redis connections."""
        await self.http.aclose()
        await self.redis.aclose()
        await self.engine.dispose()


def build_services(config: FramevoryConfig, secrets: SecretResolver) -> Services:
    """Create the shared resources from configuration."""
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
    http = httpx.AsyncClient(timeout=10.0, follow_redirects=False)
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
        invitations=InvitationService(security, audit),
        groups=GroupService(audit),
        setup=SetupService(passwords, organizations, audit),
        user_admin=UserAdminService(auth, sessions, audit),
        oidc=OidcService(config.auth.oidc, secrets, redis, audit, http),
        http=http,
    )
