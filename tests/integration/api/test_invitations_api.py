from datetime import timedelta

from httpx import AsyncClient
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncEngine

from framevory.orgs.models import Invitation
from integration.support import ClientFactory, MakeUser, create_org, sign_in

NEW_PASSWORD = "welcome to the team"


async def _admin_with_org(
    new_client: ClientFactory, make_user: MakeUser
) -> tuple[AsyncClient, str]:
    """Return a signed-in admin and the id of their organization."""
    await make_user("alice@example.com", admin=True)
    alice = new_client()
    await sign_in(alice, "alice@example.com")
    return alice, await create_org(alice, "alpha")


async def _invite(admin: AsyncClient, org_id: str, email: str, role: str = "editor") -> str:
    """Invite an address and return the token from the link."""
    response = await admin.post(f"orgs/{org_id}/invitations", json={"email": email, "role": role})
    assert response.status_code == 201, response.text
    url = response.json()["accept_url"]
    assert url.startswith("http://testserver/invite#token=")
    return str(url.split("#token=")[1])


async def test_new_person_creates_account_and_joins(
    new_client: ClientFactory, make_user: MakeUser
) -> None:
    """An invited address without an account signs up through the invitation."""
    alice, alpha = await _admin_with_org(new_client, make_user)
    token = await _invite(alice, alpha, "New.Person@Example.com")
    guest = new_client()
    preview = await guest.post("invitations/preview", json={"token": token})
    assert preview.status_code == 200
    assert preview.json()["organization_name"] == "Alpha"
    assert preview.json()["email"] == "new.person@example.com"
    missing = await guest.post("invitations/accept", json={"token": token})
    assert missing.status_code == 422
    assert missing.json()["code"] == "account_required"
    accepted = await guest.post(
        "invitations/accept",
        json={"token": token, "display_name": "New Person", "password": NEW_PASSWORD},
    )
    assert accepted.status_code == 200
    assert accepted.json()["role"] == "editor"
    assert accepted.json()["csrf_token"]
    orgs = (await guest.get("orgs")).json()
    assert [(item["id"], item["role"]) for item in orgs] == [(alpha, "editor")]
    reused = await new_client().post(
        "invitations/accept",
        json={"token": token, "display_name": "Someone", "password": NEW_PASSWORD},
    )
    assert reused.status_code == 422
    assert reused.json()["code"] == "invalid_invitation"


async def test_existing_user_must_sign_in_with_invited_address(
    new_client: ClientFactory, make_user: MakeUser
) -> None:
    """Existing accounts accept while signed in, and only for their own address."""
    alice, alpha = await _admin_with_org(new_client, make_user)
    await make_user("bob@example.com")
    await make_user("carol@example.com")
    token = await _invite(alice, alpha, "bob@example.com")
    anonymous = await new_client().post(
        "invitations/accept",
        json={"token": token, "display_name": "Bob", "password": NEW_PASSWORD},
    )
    assert anonymous.status_code == 409
    assert anonymous.json()["code"] == "account_exists"
    carol = new_client()
    await sign_in(carol, "carol@example.com")
    mismatch = await carol.post("invitations/accept", json={"token": token})
    assert mismatch.status_code == 403
    assert mismatch.json()["code"] == "invitation_email_mismatch"
    bob = new_client()
    await sign_in(bob, "bob@example.com")
    assert (await bob.post("invitations/accept", json={"token": token})).status_code == 200
    assert (await bob.get(f"orgs/{alpha}")).json()["role"] == "editor"


async def test_expired_invitation_is_refused(
    new_client: ClientFactory, make_user: MakeUser, owner_engine: AsyncEngine
) -> None:
    """An invitation past its expiry can no longer be previewed or accepted."""
    alice, alpha = await _admin_with_org(new_client, make_user)
    token = await _invite(alice, alpha, "late@example.com")
    async with owner_engine.begin() as connection:
        await connection.execute(
            update(Invitation).values(expires_at=Invitation.created_at - timedelta(seconds=1))
        )
    guest = new_client()
    preview = await guest.post("invitations/preview", json={"token": token})
    assert preview.status_code == 422
    accept = await guest.post(
        "invitations/accept",
        json={"token": token, "display_name": "Late", "password": NEW_PASSWORD},
    )
    assert accept.status_code == 422
    assert accept.json()["code"] == "invalid_invitation"
    assert (await alice.get(f"orgs/{alpha}/invitations")).json() == []


async def test_revoked_and_replaced_invitations_stop_working(
    new_client: ClientFactory, make_user: MakeUser
) -> None:
    """Revoking or re-inviting the same address invalidates earlier links."""
    alice, alpha = await _admin_with_org(new_client, make_user)
    first = await _invite(alice, alpha, "dan@example.com")
    second = await _invite(alice, alpha, "dan@example.com", role="viewer")
    guest = new_client()
    assert (await guest.post("invitations/preview", json={"token": first})).status_code == 422
    pending = (await alice.get(f"orgs/{alpha}/invitations")).json()
    assert [item["role"] for item in pending] == ["viewer"]
    revoked = await alice.delete(f"orgs/{alpha}/invitations/{pending[0]['id']}")
    assert revoked.status_code == 204
    assert (await guest.post("invitations/preview", json={"token": second})).status_code == 422


async def test_member_cannot_be_invited_twice(
    new_client: ClientFactory, make_user: MakeUser
) -> None:
    """Inviting an existing member is a conflict."""
    alice, alpha = await _admin_with_org(new_client, make_user)
    response = await alice.post(
        f"orgs/{alpha}/invitations", json={"email": "alice@example.com", "role": "viewer"}
    )
    assert response.status_code == 409
    assert response.json()["code"] == "already_member"
