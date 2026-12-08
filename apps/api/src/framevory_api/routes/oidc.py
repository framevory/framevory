from fastapi import APIRouter, Request, Response
from fastapi.responses import RedirectResponse

from framevory.audit.models import AuditResult
from framevory.audit.service import AuditEntry
from framevory.auth.models import AuthMethod
from framevory.auth.oidc import OidcError
from framevory.common.errors import DomainError
from framevory_api.cookies import set_session_cookies
from framevory_api.deps import CurrentPrincipal, Db, ServicesDep
from framevory_api.schemas import OidcLinkStart, OidcProviderOut
from framevory_api.services import Services

router = APIRouter(prefix="/auth/oidc", tags=["auth"])

STATE_COOKIE = "fv_oidc_state"
STATE_COOKIE_PATH = "/api/v1/auth/oidc"
STATE_COOKIE_SECONDS = 600


def _callback_uri(services: Services, provider_id: str) -> str:
    """Return the redirect URI registered at the provider."""
    return services.public_link(f"/api/v1/auth/oidc/{provider_id}/callback")


def _set_state_cookie(response: Response, state: str, *, secure: bool) -> None:
    """Bind the sign-in to this browser."""
    response.set_cookie(
        STATE_COOKIE,
        state,
        max_age=STATE_COOKIE_SECONDS,
        path=STATE_COOKIE_PATH,
        secure=secure,
        httponly=True,
        samesite="lax",
    )


@router.get("/providers")
async def list_providers(services: ServicesDep) -> list[OidcProviderOut]:
    """List the external sign-in providers."""
    return [
        OidcProviderOut(id=provider.id, display_name=provider.display_name)
        for provider in services.oidc.providers()
    ]


@router.get("/{provider_id}/start")
async def start_login(provider_id: str, services: ServicesDep) -> RedirectResponse:
    """Send the browser to the provider to sign in."""
    url, state = await services.oidc.start(
        provider_id, redirect_uri=_callback_uri(services, provider_id), mode="login"
    )
    response = RedirectResponse(url, status_code=302)
    _set_state_cookie(response, state, secure=services.secure_cookies)
    return response


@router.post("/{provider_id}/link")
async def start_link(
    provider_id: str, principal: CurrentPrincipal, response: Response, services: ServicesDep
) -> OidcLinkStart:
    """Return the provider URL that links an external account to the signed-in user."""
    url, state = await services.oidc.start(
        provider_id,
        redirect_uri=_callback_uri(services, provider_id),
        mode="link",
        user_id=principal.user_id,
    )
    _set_state_cookie(response, state, secure=services.secure_cookies)
    return OidcLinkStart(authorization_url=url)


@router.get("/{provider_id}/callback")
async def callback(
    provider_id: str,
    request: Request,
    services: ServicesDep,
    db: Db,
    code: str | None = None,
    state: str | None = None,
    error: str | None = None,
) -> RedirectResponse:
    """Finish an external sign-in and return the browser to the web application."""
    try:
        if error or not code or not state:
            raise OidcError("The provider did not complete the sign-in")
        finished = await services.oidc.finish(
            db,
            provider_id,
            state=state,
            cookie_state=request.cookies.get(STATE_COOKIE),
            code=code,
            redirect_uri=_callback_uri(services, provider_id),
        )
    except DomainError as exc:
        await services.audit.record_now(
            AuditEntry(
                "auth.login", AuditResult.FAILURE, details={"method": "oidc", "reason": exc.code}
            )
        )
        response = RedirectResponse(services.public_link(f"/login?error={exc.code}"), 302)
    else:
        if finished.mode == "login":
            issued = await services.sessions.issue(db, finished.user_id, AuthMethod.OIDC)
            await services.audit.record(
                db,
                AuditEntry(
                    "auth.login",
                    AuditResult.SUCCESS,
                    actor_user_id=finished.user_id,
                    details={"method": "oidc"},
                ),
            )
            response = RedirectResponse(services.public_link("/"), 302)
            set_session_cookies(response, issued, secure=services.secure_cookies)
        else:
            response = RedirectResponse(services.public_link("/settings/account?linked=1"), 302)
    response.delete_cookie(STATE_COOKIE, path=STATE_COOKIE_PATH, secure=services.secure_cookies)
    return response
