import os
from collections.abc import AsyncIterator
from contextlib import AsyncExitStack
from pathlib import Path
from urllib.parse import urlparse

import pytest
import pytest_asyncio
import respx
from httpx import ASGITransport, AsyncClient, Response
from redis.asyncio import Redis

from framevory.config.loader import parse_config
from framevory.config.secrets import SecretResolver
from framevory_api.app import create_app
from integration.fake_idp import CLIENT_ID, CLIENT_SECRET, ISSUER, FakeIdp
from integration.support import ClientFactory, MakeUser, sign_in

PROVIDER = "test-idp"


@pytest.fixture
def idp() -> FakeIdp:
    """Return a fresh fake provider."""
    return FakeIdp()


@pytest_asyncio.fixture
async def oidc_client(idp: FakeIdp, migrated: None, redis: Redis) -> AsyncIterator[ClientFactory]:
    """Create clients for an API configured with the fake provider."""
    config = parse_config(
        {
            "schema_version": 1,
            "instance": {"public_url": "http://testserver"},
            "auth": {
                "oidc": [
                    {
                        "id": PROVIDER,
                        "display_name": "Test IdP",
                        "issuer": ISSUER,
                        "client_id": CLIENT_ID,
                        "client_secret_ref": "oidc_test_secret",
                    }
                ]
            },
        }
    )
    environ = {**os.environ, "FRAMEVORY_SECRET_OIDC_TEST_SECRET": CLIENT_SECRET}
    app = create_app(config, SecretResolver(Path("/nonexistent-secrets"), environ))
    with respx.mock(assert_all_mocked=True, assert_all_called=False) as router:
        idp.install(router)
        async with app.router.lifespan_context(app), AsyncExitStack() as stack:

            def factory() -> AsyncClient:
                client = AsyncClient(
                    transport=ASGITransport(app=app), base_url="http://testserver/api/v1/"
                )
                stack.push_async_callback(client.aclose)
                return client

            yield factory


async def _login_redirect(client: AsyncClient, idp: FakeIdp, subject: str) -> Response:
    """Run a provider sign-in in one browser and return the callback response."""
    start = await client.get(f"auth/oidc/{PROVIDER}/start")
    assert start.status_code == 302
    code, state = idp.authorize(start.headers["location"], subject)
    return await client.get(f"auth/oidc/{PROVIDER}/callback", params={"code": code, "state": state})


async def _link(client: AsyncClient, idp: FakeIdp, subject: str) -> Response:
    """Link a provider account to the signed-in user of this client."""
    start = await client.post(f"auth/oidc/{PROVIDER}/link")
    assert start.status_code == 200
    code, state = idp.authorize(start.json()["authorization_url"], subject)
    return await client.get(f"auth/oidc/{PROVIDER}/callback", params={"code": code, "state": state})


def _target(response: Response) -> str:
    """Return the path and query the callback redirects to."""
    assert response.status_code == 302
    location = urlparse(response.headers["location"])
    return f"{location.path}?{location.query}" if location.query else location.path


async def test_providers_are_listed(oidc_client: ClientFactory) -> None:
    """The login page can show the configured providers."""
    response = await oidc_client().get("auth/oidc/providers")
    assert response.json() == [{"id": PROVIDER, "display_name": "Test IdP"}]


async def test_unlinked_identity_fails_closed(oidc_client: ClientFactory, idp: FakeIdp) -> None:
    """A valid provider account that is not linked to a user cannot sign in."""
    client = oidc_client()
    response = await _login_redirect(client, idp, "subject-1")
    assert _target(response) == "/login?error=oidc_unmapped"
    assert (await client.get("me")).status_code == 401


async def test_linked_identity_signs_in(
    oidc_client: ClientFactory, idp: FakeIdp, make_user: MakeUser
) -> None:
    """After linking, the provider account signs in as the same user."""
    await make_user("ada@example.com")
    owner = oidc_client()
    await sign_in(owner, "ada@example.com")
    assert _target(await _link(owner, idp, "subject-1")) == "/settings/account?linked=1"
    identities = (await owner.get("me/identities")).json()
    assert [item["issuer"] for item in identities] == [ISSUER]
    browser = oidc_client()
    assert _target(await _login_redirect(browser, idp, "subject-1")) == "/"
    me = await browser.get("me")
    assert me.status_code == 200
    assert me.json()["email"] == "ada@example.com"


async def test_callback_needs_the_browser_that_started(
    oidc_client: ClientFactory, idp: FakeIdp, make_user: MakeUser
) -> None:
    """A callback replayed in another browser, or twice, is refused."""
    await make_user("ada@example.com")
    owner = oidc_client()
    await sign_in(owner, "ada@example.com")
    await _link(owner, idp, "subject-1")
    browser, attacker = oidc_client(), oidc_client()
    start = await browser.get(f"auth/oidc/{PROVIDER}/start")
    code, state = idp.authorize(start.headers["location"], "subject-1")
    params = {"code": code, "state": state}
    stolen = await attacker.get(f"auth/oidc/{PROVIDER}/callback", params=params)
    assert _target(stolen) == "/login?error=oidc_failed"
    assert (await attacker.get("me")).status_code == 401
    first = await browser.get(f"auth/oidc/{PROVIDER}/callback", params=params)
    assert _target(first) == "/"
    replay = await browser.get(f"auth/oidc/{PROVIDER}/callback", params=params)
    assert _target(replay) == "/login?error=oidc_failed"


@pytest.mark.parametrize("tamper", ["nonce", "audience", "issuer", "expired", "signature", "hs256"])
async def test_invalid_id_tokens_are_refused(
    oidc_client: ClientFactory, idp: FakeIdp, make_user: MakeUser, tamper: str
) -> None:
    """ID tokens with a wrong nonce, audience, issuer, expiry, key or algorithm fail."""
    await make_user("ada@example.com")
    owner = oidc_client()
    await sign_in(owner, "ada@example.com")
    await _link(owner, idp, "subject-1")
    idp.tamper = tamper
    browser = oidc_client()
    assert _target(await _login_redirect(browser, idp, "subject-1")) == "/login?error=oidc_failed"
    assert (await browser.get("me")).status_code == 401


async def test_identity_cannot_be_linked_to_two_users(
    oidc_client: ClientFactory, idp: FakeIdp, make_user: MakeUser
) -> None:
    """An external account belongs to one user only."""
    await make_user("ada@example.com")
    await make_user("bob@example.com")
    ada, bob = oidc_client(), oidc_client()
    await sign_in(ada, "ada@example.com")
    await sign_in(bob, "bob@example.com")
    await _link(ada, idp, "subject-1")
    assert _target(await _link(bob, idp, "subject-1")) == "/login?error=identity_in_use"
    assert (await bob.get("me/identities")).json() == []


async def test_disabled_user_cannot_sign_in_with_provider(
    oidc_client: ClientFactory, idp: FakeIdp, make_user: MakeUser, redis: Redis
) -> None:
    """Disabling the account also blocks external sign-in."""
    await make_user("root@example.com", admin=True)
    ada = await make_user("ada@example.com")
    owner, root = oidc_client(), oidc_client()
    await sign_in(owner, "ada@example.com")
    await sign_in(root, "root@example.com")
    await _link(owner, idp, "subject-1")
    await root.patch(f"admin/users/{ada.id}", json={"status": "disabled"})
    response = await _login_redirect(oidc_client(), idp, "subject-1")
    assert _target(response) == "/login?error=oidc_unmapped"


async def test_unknown_provider_is_not_found(oidc_client: ClientFactory) -> None:
    """Only configured providers can start a sign-in."""
    assert (await oidc_client().get("auth/oidc/other/start")).status_code == 404
