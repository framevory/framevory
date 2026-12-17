from fastapi import Response

from framevory.auth.sessions import IssuedSession
from framevory.common.clock import utcnow

SESSION_COOKIE = "fv_session"
CSRF_COOKIE = "fv_csrf"
CSRF_HEADER = "X-CSRF-Token"


def set_session_cookies(response: Response, issued: IssuedSession, *, secure: bool) -> None:
    """Store the session token in an HttpOnly cookie and the CSRF token in a readable one."""
    max_age = max(int((issued.expires_at - utcnow()).total_seconds()), 0)
    response.set_cookie(
        SESSION_COOKIE,
        issued.token,
        max_age=max_age,
        path="/api",
        secure=secure,
        httponly=True,
        samesite="lax",
    )
    response.set_cookie(
        CSRF_COOKIE,
        issued.csrf_token,
        max_age=max_age,
        path="/",
        secure=secure,
        httponly=False,
        samesite="strict",
    )


def clear_session_cookies(response: Response, *, secure: bool) -> None:
    """Remove both session cookies from the browser."""
    response.delete_cookie(SESSION_COOKIE, path="/api", secure=secure, httponly=True)
    response.delete_cookie(CSRF_COOKIE, path="/", secure=secure, samesite="strict")
