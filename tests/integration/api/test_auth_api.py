from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine

from framevory.audit.models import AuditEvent
from framevory_api.cookies import CSRF_HEADER, SESSION_COOKIE
from integration.support import DEFAULT_PASSWORD as PASSWORD
from integration.support import ClientFactory, MakeUser, csrf_cookie, sign_in


async def test_login_sets_cookies_and_me_returns_user(
    client: AsyncClient, make_user: MakeUser
) -> None:
    """A valid login starts a session that identifies the user."""
    await make_user("ada@example.com")
    response = await sign_in(client, " Ada@Example.com ")
    assert response.status_code == 200
    assert client.cookies.get(SESSION_COOKIE)
    assert csrf_cookie(client) == response.json()["csrf_token"]
    me = await client.get("me")
    assert me.status_code == 200
    assert me.json()["email"] == "ada@example.com"
    assert me.headers["X-Request-ID"]


async def test_wrong_password_and_unknown_email_look_the_same(
    client: AsyncClient, make_user: MakeUser, owner_engine: AsyncEngine
) -> None:
    """Failures do not reveal whether an account exists and are audited."""
    await make_user("ada@example.com")
    wrong = await sign_in(client, "ada@example.com", "wrong password here")
    unknown = await sign_in(client, "nobody@example.com", "wrong password here")
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json()["code"] == unknown.json()["code"] == "invalid_credentials"
    assert wrong.json()["detail"] == unknown.json()["detail"]
    assert wrong.headers["content-type"] == "application/problem+json"
    async with owner_engine.connect() as connection:
        results = (await connection.scalars(select(AuditEvent.result))).all()
    assert results == ["failure", "failure"]


async def test_repeated_failures_are_rate_limited(client: AsyncClient, make_user: MakeUser) -> None:
    """After the per-account limit even the right password is refused for a while."""
    await make_user("ada@example.com")
    for _ in range(10):
        assert (await sign_in(client, "ada@example.com", "wrong password here")).status_code == 401
    response = await sign_in(client, "ADA@example.com")
    assert response.status_code == 429
    assert response.json()["code"] == "rate_limited"
    assert int(response.headers["Retry-After"]) > 0


async def test_mutation_without_csrf_token_is_refused(
    client: AsyncClient, make_user: MakeUser
) -> None:
    """A valid cookie alone cannot change state."""
    await make_user("ada@example.com")
    await sign_in(client, "ada@example.com")
    del client.headers[CSRF_HEADER]
    response = await client.post("auth/logout")
    assert response.status_code == 403
    assert response.json()["code"] == "csrf_failed"
    client.headers[CSRF_HEADER] = "not-the-token"
    assert (await client.post("auth/logout")).status_code == 403
    assert (await client.get("me")).status_code == 200


async def test_logout_revokes_the_session(client: AsyncClient, make_user: MakeUser) -> None:
    """A token stays invalid after logout even if the browser keeps it."""
    await make_user("ada@example.com")
    await sign_in(client, "ada@example.com")
    token = client.cookies[SESSION_COOKIE]
    assert (await client.post("auth/logout")).status_code == 204
    client.cookies.set(SESSION_COOKIE, token, path="/api")
    response = await client.get("me")
    assert response.status_code == 401
    assert response.json()["code"] == "not_authenticated"


async def test_refresh_rotates_the_token(client: AsyncClient, make_user: MakeUser) -> None:
    """The previous token stops working after a refresh."""
    await make_user("ada@example.com")
    await sign_in(client, "ada@example.com")
    old_token = client.cookies[SESSION_COOKIE]
    response = await client.post("auth/refresh")
    assert response.status_code == 200
    client.headers[CSRF_HEADER] = response.json()["csrf_token"]
    assert client.cookies[SESSION_COOKIE] != old_token
    assert (await client.get("me")).status_code == 200
    client.cookies.set(SESSION_COOKIE, old_token, path="/api")
    assert (await client.get("me")).status_code == 401


async def test_password_change_revokes_other_sessions(
    new_client: ClientFactory, make_user: MakeUser
) -> None:
    """Changing the password keeps the current session and ends the others."""
    await make_user("ada@example.com")
    laptop, phone = new_client(), new_client()
    await sign_in(laptop, "ada@example.com")
    await sign_in(phone, "ada@example.com")
    response = await laptop.post(
        "me/password",
        json={"current_password": PASSWORD, "new_password": "a much better passphrase"},
    )
    assert response.status_code == 204
    assert (await laptop.get("me")).status_code == 200
    assert (await phone.get("me")).status_code == 401
    assert (await sign_in(new_client(), "ada@example.com")).status_code == 401
    assert (
        await sign_in(new_client(), "ada@example.com", "a much better passphrase")
    ).status_code == 200


async def test_short_new_password_is_rejected(client: AsyncClient, make_user: MakeUser) -> None:
    """The password policy applies to password changes."""
    await make_user("ada@example.com")
    await sign_in(client, "ada@example.com")
    response = await client.post(
        "me/password", json={"current_password": PASSWORD, "new_password": "short"}
    )
    assert response.status_code == 422
    assert response.json()["code"] == "password_too_short"


async def test_user_can_revoke_own_session_only(
    new_client: ClientFactory, make_user: MakeUser
) -> None:
    """Session revocation ends another device and hides other users' sessions."""
    await make_user("ada@example.com")
    await make_user("bob@example.com")
    laptop, phone, bob = new_client(), new_client(), new_client()
    await sign_in(laptop, "ada@example.com")
    await sign_in(phone, "ada@example.com")
    await sign_in(bob, "bob@example.com")
    sessions = (await laptop.get("me/sessions")).json()
    assert len(sessions) == 2
    other = next(item for item in sessions if not item["current"])
    assert (await bob.delete(f"me/sessions/{other['id']}")).status_code == 404
    assert (await phone.get("me")).status_code == 200
    assert (await laptop.delete(f"me/sessions/{other['id']}")).status_code == 204
    assert (await phone.get("me")).status_code == 401


async def test_validation_errors_do_not_echo_input(client: AsyncClient) -> None:
    """Problem details name the field but never repeat the submitted value."""
    response = await client.post(
        "auth/login", json={"email": "ada@example.com", "password": "", "extra": "s3cret-value"}
    )
    assert response.status_code == 422
    assert response.json()["code"] == "validation_error"
    assert "s3cret-value" not in response.text


async def test_unknown_route_returns_problem(client: AsyncClient) -> None:
    """Framework errors also use problem details with a request id."""
    response = await client.get("does-not-exist", headers={"X-Request-ID": "trace-12345678"})
    assert response.status_code == 404
    assert response.json()["code"] == "not_found"
    assert response.json()["request_id"] == "trace-12345678"
    assert response.headers["X-Request-ID"] == "trace-12345678"
