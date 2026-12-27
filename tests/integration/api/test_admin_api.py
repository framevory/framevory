from httpx import AsyncClient

from integration.support import ClientFactory, MakeUser, create_org, sign_in

NEW_PASSWORD = "chosen by the new user"


async def _admin(new_client: ClientFactory, make_user: MakeUser) -> AsyncClient:
    """Return a signed-in instance admin."""
    await make_user("root@example.com", admin=True)
    root = new_client()
    await sign_in(root, "root@example.com")
    return root


async def test_regular_user_cannot_use_admin_routes(
    client: AsyncClient, make_user: MakeUser
) -> None:
    """Instance administration requires the instance admin flag."""
    await make_user("carol@example.com")
    await sign_in(client, "carol@example.com")
    for response in (
        await client.get("admin/users"),
        await client.get("admin/organizations"),
        await client.get("admin/audit"),
        await client.post("admin/users", json={"email": "x@example.com", "display_name": "X"}),
    ):
        assert response.status_code == 403


async def test_created_user_sets_password_through_link(
    new_client: ClientFactory, make_user: MakeUser
) -> None:
    """A new account has no password until its owner uses the one-time link."""
    root = await _admin(new_client, make_user)
    created = await root.post(
        "admin/users", json={"email": "Dana@Example.com", "display_name": "Dana"}
    )
    assert created.status_code == 201
    assert created.json()["user"]["email"] == "dana@example.com"
    token = created.json()["password_url"].split("#token=")[1]
    guest = new_client()
    assert (await sign_in(guest, "dana@example.com", NEW_PASSWORD)).status_code == 401
    body = {"token": token, "new_password": NEW_PASSWORD}
    assert (await guest.post("auth/password-reset/complete", json=body)).status_code == 204
    assert (await sign_in(guest, "dana@example.com", NEW_PASSWORD)).status_code == 200


async def test_disabling_a_user_ends_sessions_and_blocks_login(
    new_client: ClientFactory, make_user: MakeUser
) -> None:
    """Disabled accounts lose their sessions until they are enabled again."""
    root = await _admin(new_client, make_user)
    carol = await make_user("carol@example.com")
    carol_client = new_client()
    await sign_in(carol_client, "carol@example.com")
    disabled = await root.patch(f"admin/users/{carol.id}", json={"status": "disabled"})
    assert disabled.status_code == 200
    assert disabled.json()["status"] == "disabled"
    assert (await carol_client.get("me")).status_code == 401
    assert (await sign_in(new_client(), "carol@example.com")).status_code == 401
    await root.patch(f"admin/users/{carol.id}", json={"status": "active"})
    assert (await sign_in(new_client(), "carol@example.com")).status_code == 200


async def test_admin_cannot_lock_themselves_out(
    new_client: ClientFactory, make_user: MakeUser
) -> None:
    """An admin cannot disable or demote their own account."""
    root = await _admin(new_client, make_user)
    me = (await root.get("me")).json()["id"]
    for change in ({"status": "disabled"}, {"is_instance_admin": False}):
        response = await root.patch(f"admin/users/{me}", json=change)
        assert response.status_code == 409
        assert response.json()["code"] == "self_lockout"


async def test_session_revocation_signs_user_out_everywhere(
    new_client: ClientFactory, make_user: MakeUser
) -> None:
    """Revoking a user's sessions ends every device."""
    root = await _admin(new_client, make_user)
    carol = await make_user("carol@example.com")
    laptop, phone = new_client(), new_client()
    await sign_in(laptop, "carol@example.com")
    await sign_in(phone, "carol@example.com")
    assert (await root.delete(f"admin/users/{carol.id}/sessions")).status_code == 204
    assert (await laptop.get("me")).status_code == 401
    assert (await phone.get("me")).status_code == 401


async def test_admin_sees_organizations_but_not_their_content(
    new_client: ClientFactory, make_user: MakeUser
) -> None:
    """Instance admins list every organization without implicit membership."""
    root = await _admin(new_client, make_user)
    await make_user("bruno@example.com", admin=True)
    bruno = new_client()
    await sign_in(bruno, "bruno@example.com")
    beta = await create_org(bruno, "beta")
    listed = (await root.get("admin/organizations")).json()
    assert [item["slug"] for item in listed] == ["beta"]
    assert (await root.get(f"orgs/{beta}")).status_code == 404
    assert (await root.get(f"orgs/{beta}/members")).status_code == 404


async def test_user_list_pages_and_instance_audit(
    new_client: ClientFactory, make_user: MakeUser
) -> None:
    """Accounts page with a cursor and instance events are audited without addresses."""
    root = await _admin(new_client, make_user)
    for name in ("ann", "ben", "cat"):
        await make_user(f"{name}@example.com")
    first = (await root.get("admin/users", params={"limit": 2})).json()
    rest = (await root.get("admin/users", params={"cursor": first["next_cursor"]})).json()
    emails = [item["email"] for item in first["items"] + rest["items"]]
    assert emails == ["root@example.com", "ann@example.com", "ben@example.com", "cat@example.com"]
    assert rest["next_cursor"] is None
    await root.post("admin/users", json={"email": "dana@example.com", "display_name": "Dana"})
    audit = await root.get("admin/audit")
    actions = [item["action"] for item in audit.json()["items"]]
    assert actions[:3] == ["user.create", "auth.password_reset_issue", "auth.login"]
    assert {item["actor_name"] for item in audit.json()["items"][:3]} == {"Root"}
    assert "@" not in audit.text
