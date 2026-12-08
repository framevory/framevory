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


async def create_org(client: AsyncClient, slug: str) -> str:
    """Create an organization as a signed-in instance admin and return its id."""
    response = await client.post("orgs", json={"name": slug.title(), "slug": slug})
    assert response.status_code == 201, response.text
    return str(response.json()["id"])


async def invite_and_join(
    admin: AsyncClient, member: AsyncClient, org_id: str, email: str, role: str
) -> None:
    """Invite a signed-in user and accept the invitation as that user."""
    response = await admin.post(f"orgs/{org_id}/invitations", json={"email": email, "role": role})
    assert response.status_code == 201, response.text
    token = response.json()["accept_url"].split("#token=")[1]
    accepted = await member.post("invitations/accept", json={"token": token})
    assert accepted.status_code == 200, accepted.text
