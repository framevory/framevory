from collections.abc import Awaitable, Callable

from httpx import AsyncClient, Response

from framevory.auth.models import User
from framevory_api.cookies import CSRF_COOKIE, CSRF_HEADER

DEFAULT_PASSWORD = "correct horse battery"

MakeUser = Callable[..., Awaitable[User]]
ClientFactory = Callable[[], AsyncClient]


async def sign_in(client: AsyncClient, email: str, password: str = DEFAULT_PASSWORD) -> Response:
    """Log in and make later requests send the CSRF header."""
    response = await client.post("auth/login", json={"email": email, "password": password})
    if response.status_code == 200:
        client.headers[CSRF_HEADER] = response.json()["csrf_token"]
    return response


def csrf_cookie(client: AsyncClient) -> str | None:
    """Return the readable CSRF cookie the browser would hold."""
    return client.cookies.get(CSRF_COOKIE)
