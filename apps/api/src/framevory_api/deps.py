from collections.abc import AsyncIterator
from typing import Annotated, cast

from fastapi import Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from framevory.auth.sessions import Principal
from framevory.auth.tokens import tokens_match
from framevory.common.errors import AuthenticationError, PermissionDeniedError
from framevory.db.context import set_request_context
from framevory_api.cookies import CSRF_HEADER, SESSION_COOKIE
from framevory_api.services import Services

SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})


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


async def current_principal(
    request: Request, principal: Annotated[Principal | None, Depends(optional_principal)]
) -> Principal:
    """Require a valid session and a CSRF token on state-changing requests."""
    if principal is None:
        raise AuthenticationError("Sign in to continue")
    if request.method not in SAFE_METHODS:
        csrf_token = request.headers.get(CSRF_HEADER, "")
        if not csrf_token or not tokens_match(csrf_token, principal.csrf_hash):
            raise PermissionDeniedError("Missing or invalid CSRF token", code="csrf_failed")
    return principal


CurrentPrincipal = Annotated[Principal, Depends(current_principal)]


def client_ip(request: Request) -> str:
    """Return the client address as resolved by the trusted proxy headers."""
    return request.client.host if request.client else "unknown"
