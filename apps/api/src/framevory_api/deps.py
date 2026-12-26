from collections.abc import AsyncIterator
from typing import Annotated, cast
from uuid import UUID

from fastapi import Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from framevory.auth.sessions import Principal
from framevory.auth.tokens import tokens_match
from framevory.common.errors import AuthenticationError, PermissionDeniedError
from framevory.db.context import set_request_context
from framevory.orgs.access import OrgAccess, resolve_access
from framevory.provisioning.models import ServiceToken, TokenScope
from framevory_api.cookies import CSRF_HEADER, SESSION_COOKIE
from framevory_api.services import Services

SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})
BEARER = "bearer"


def get_services(request: Request) -> Services:
    """Return the shared services created at startup."""
    return cast("Services", request.app.state.services)


ServicesDep = Annotated[Services, Depends(get_services)]


async def db_session(services: ServicesDep) -> AsyncIterator[AsyncSession]:
    """Open one transaction per request; commit before the response is sent."""
    async with services.session_factory() as db, db.begin():
        yield db


Db = Annotated[AsyncSession, Depends(db_session, scope="function")]


async def optional_principal(request: Request, services: ServicesDep, db: Db) -> Principal | None:
    """Return the signed-in user, if any, and bind it to the transaction."""
    token = request.cookies.get(SESSION_COOKIE)
    if not token:
        return None
    principal = await services.sessions.authenticate(db, token)
    if principal is not None:
        await set_request_context(db, user_id=principal.user_id)
    return principal


def _verify_csrf(request: Request, principal: Principal) -> None:
    """Require the session's CSRF token on state-changing requests."""
    if request.method in SAFE_METHODS:
        return
    csrf_token = request.headers.get(CSRF_HEADER, "")
    if not csrf_token or not tokens_match(csrf_token, principal.csrf_hash):
        raise PermissionDeniedError("Missing or invalid CSRF token", code="csrf_failed")


async def maybe_principal(
    request: Request, principal: Annotated[Principal | None, Depends(optional_principal)]
) -> Principal | None:
    """Return the signed-in user, if any, after the CSRF check."""
    if principal is not None:
        _verify_csrf(request, principal)
    return principal


MaybePrincipal = Annotated[Principal | None, Depends(maybe_principal)]


async def current_principal(principal: MaybePrincipal) -> Principal:
    """Require a valid session."""
    if principal is None:
        raise AuthenticationError("Sign in to continue")
    return principal


CurrentPrincipal = Annotated[Principal, Depends(current_principal)]


async def org_access(org_id: UUID, principal: CurrentPrincipal, db: Db) -> OrgAccess:
    """Require membership of the organization named in the path."""
    return await resolve_access(db, principal.user_id, org_id)


Member = Annotated[OrgAccess, Depends(org_access)]


async def detached_member(org_id: UUID, request: Request, services: ServicesDep) -> OrgAccess:
    """Check the membership in a short transaction, for routes that wait for an AI provider."""
    async with services.session_factory() as db, db.begin():
        principal = await optional_principal(request, services, db)
        principal = await current_principal(await maybe_principal(request, principal))
        return await org_access(org_id, principal, db)


DetachedMember = Annotated[OrgAccess, Depends(detached_member)]


async def instance_admin(principal: CurrentPrincipal, db: Db) -> Principal:
    """Require an instance admin and mark the transaction for instance-level access."""
    if not principal.is_instance_admin:
        raise PermissionDeniedError("This action requires an instance admin")
    await set_request_context(db, user_id=principal.user_id, instance_admin=True)
    return principal


InstanceAdmin = Annotated[Principal, Depends(instance_admin)]


def client_ip(request: Request) -> str:
    """Return the client address as resolved by the trusted proxy headers."""
    return request.client.host if request.client else "unknown"


async def _service_token(
    request: Request, services: ServicesDep, db: Db, scope: TokenScope
) -> ServiceToken:
    """Check the bearer token of a control plane or monitoring call; cookies do not count."""
    scheme, _, secret = request.headers.get("Authorization", "").partition(" ")
    if scheme.lower() != BEARER or not secret.strip():
        raise AuthenticationError("Send a service token", code="not_authenticated")
    token = await services.service_tokens.authenticate(db, secret.strip(), scope)
    await set_request_context(db, instance_admin=True)
    return token


async def provisioning_token(request: Request, services: ServicesDep, db: Db) -> ServiceToken:
    """Require a service token with the provisioning scope."""
    return await _service_token(request, services, db, TokenScope.PROVISIONING)


ProvisioningToken = Annotated[ServiceToken, Depends(provisioning_token)]


async def metrics_token(request: Request, services: ServicesDep, db: Db) -> ServiceToken:
    """Require a service token with the metrics scope."""
    return await _service_token(request, services, db, TokenScope.METRICS)


MetricsToken = Annotated[ServiceToken, Depends(metrics_token)]
