from datetime import timedelta
from typing import cast

import pytest
from fastapi import FastAPI
from sqlalchemy import update

from framevory.common.clock import utcnow
from framevory.common.errors import ConflictError
from framevory.system.models import SetupToken
from framevory.system.setup import SETUP_TOKEN_TTL
from framevory_api.services import Services
from integration.support import ClientFactory, MakeUser

PASSWORD = "first admin passphrase"


async def _setup_token(api_app: FastAPI) -> str:
    """Issue a setup token the way the command line does."""
    services = cast("Services", api_app.state.services)
    async with services.session_factory() as db, db.begin():
        return await services.setup.create_token(db)


def _body(token: str) -> dict[str, str]:
    """Return a complete setup request."""
    return {
        "token": token,
        "email": "Root@Example.com",
        "display_name": "Root",
        "password": PASSWORD,
        "organization_name": "Studio",
        "organization_slug": "studio",
    }


async def test_setup_creates_admin_and_organization_once(
    api_app: FastAPI, new_client: ClientFactory
) -> None:
    """Setup needs the one-time token, signs the admin in and then closes."""
    client = new_client()
    assert (await client.get("setup/status")).json() == {"setup_required": True}
    token = await _setup_token(api_app)
    wrong = await client.post("setup/complete", json=_body("x" * 43))
    assert wrong.status_code == 401
    done = await client.post("setup/complete", json=_body(token))
    assert done.status_code == 200
    assert done.json()["user"]["is_instance_admin"] is True
    client.headers["X-CSRF-Token"] = done.json()["csrf_token"]
    orgs = (await client.get("orgs")).json()
    assert [(item["slug"], item["role"]) for item in orgs] == [("studio", "admin")]
    assert (await client.get("setup/status")).json() == {"setup_required": False}
    again = await new_client().post("setup/complete", json=_body(token))
    assert again.status_code == 409
    assert again.json()["code"] == "setup_complete"


async def test_setup_token_cannot_be_issued_after_setup(
    api_app: FastAPI, make_user: MakeUser
) -> None:
    """Once an instance admin exists no new setup token is issued."""
    await make_user("root@example.com", admin=True)
    services = cast("Services", api_app.state.services)
    async with services.session_factory() as db, db.begin():
        with pytest.raises(ConflictError) as caught:
            await services.setup.create_token(db)
    assert caught.value.code == "setup_complete"


async def test_expired_setup_token_is_refused(api_app: FastAPI, new_client: ClientFactory) -> None:
    """A setup link stops working after 24 hours and setup stays open."""
    assert timedelta(hours=24) == SETUP_TOKEN_TTL
    token = await _setup_token(api_app)
    services = cast("Services", api_app.state.services)
    async with services.session_factory() as db, db.begin():
        await db.execute(update(SetupToken).values(expires_at=utcnow() - timedelta(seconds=1)))
    client = new_client()

    response = await client.post("setup/complete", json=_body(token))

    assert response.status_code == 401
    assert response.json()["code"] == "invalid_token"
    assert (await client.get("setup/status")).json() == {"setup_required": True}
