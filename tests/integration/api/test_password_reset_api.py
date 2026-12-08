from datetime import timedelta
from typing import cast
from uuid import UUID

from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import update

from framevory.auth.models import PasswordReset
from framevory_api.services import Services
from integration.support import ClientFactory, MakeUser, sign_in

NEW_PASSWORD = "brand new passphrase"


def _services(api_app: FastAPI) -> Services:
    """Return the services of the running application."""
    return cast("Services", api_app.state.services)


async def _issue_reset(api_app: FastAPI, user_id: UUID) -> str:
    """Issue a reset token the way an administrator would."""
    services = _services(api_app)
    async with services.session_factory() as db, db.begin():
        issued = await services.auth.issue_reset(db, user_id, None)
    return issued.token


async def test_reset_sets_password_and_revokes_sessions(
    api_app: FastAPI, new_client: ClientFactory, make_user: MakeUser
) -> None:
    """Completing a reset changes the password and signs out every device."""
    user = await make_user("ada@example.com")
    device = new_client()
    await sign_in(device, "ada@example.com")
    token = await _issue_reset(api_app, user.id)
    anonymous = new_client()
    body = {"token": token, "new_password": NEW_PASSWORD}
    assert (await anonymous.post("auth/password-reset/complete", json=body)).status_code == 204
    assert (await device.get("me")).status_code == 401
    assert (await sign_in(new_client(), "ada@example.com", NEW_PASSWORD)).status_code == 200
    reused = await anonymous.post("auth/password-reset/complete", json=body)
    assert reused.status_code == 422
    assert reused.json()["code"] == "invalid_token"


async def test_replaced_or_expired_reset_token_is_rejected(
    api_app: FastAPI, client: AsyncClient, make_user: MakeUser
) -> None:
    """Only the newest unexpired token works."""
    user = await make_user("ada@example.com")
    first = await _issue_reset(api_app, user.id)
    second = await _issue_reset(api_app, user.id)
    body = {"token": first, "new_password": NEW_PASSWORD}
    assert (await client.post("auth/password-reset/complete", json=body)).status_code == 422
    async with _services(api_app).session_factory() as db, db.begin():
        await db.execute(
            update(PasswordReset).values(expires_at=PasswordReset.created_at - timedelta(minutes=1))
        )
    body = {"token": second, "new_password": NEW_PASSWORD}
    assert (await client.post("auth/password-reset/complete", json=body)).status_code == 422
