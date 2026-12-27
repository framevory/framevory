from httpx import AsyncClient

from integration.support import ClientFactory, MakeUser, create_org, invite_and_join, sign_in


async def _team(new_client: ClientFactory, make_user: MakeUser) -> tuple[AsyncClient, str, str]:
    """Return an admin client, the organization id and the id of an editor member."""
    await make_user("alice@example.com", admin=True)
    carol = await make_user("carol@example.com")
    alice, carol_client = new_client(), new_client()
    await sign_in(alice, "alice@example.com")
    await sign_in(carol_client, "carol@example.com")
    alpha = await create_org(alice, "alpha")
    await invite_and_join(alice, carol_client, alpha, "carol@example.com", "editor")
    return alice, alpha, str(carol.id)


async def test_last_admin_cannot_leave_or_be_demoted(
    new_client: ClientFactory, make_user: MakeUser
) -> None:
    """An organization always keeps at least one admin."""
    alice, alpha, carol_id = await _team(new_client, make_user)
    me = (await alice.get("me")).json()["id"]
    demote = await alice.patch(f"orgs/{alpha}/members/{me}", json={"role": "viewer"})
    assert demote.status_code == 409
    assert demote.json()["code"] == "last_admin"
    assert (await alice.delete(f"orgs/{alpha}/members/{me}")).status_code == 409
    promote = await alice.patch(f"orgs/{alpha}/members/{carol_id}", json={"role": "admin"})
    assert promote.status_code == 200
    assert promote.json()["role"] == "admin"
    assert (await alice.delete(f"orgs/{alpha}/members/{me}")).status_code == 204


async def test_member_list_shows_roles(new_client: ClientFactory, make_user: MakeUser) -> None:
    """Members are listed with their roles."""
    alice, alpha, _ = await _team(new_client, make_user)
    members = (await alice.get(f"orgs/{alpha}/members")).json()
    assert sorted((item["email"], item["role"]) for item in members) == [
        ("alice@example.com", "admin"),
        ("carol@example.com", "editor"),
    ]


async def test_group_lifecycle(new_client: ClientFactory, make_user: MakeUser) -> None:
    """Admins create groups, manage their members and delete them."""
    alice, alpha, carol_id = await _team(new_client, make_user)
    outsider = await make_user("zed@example.com")
    group = (await alice.post(f"orgs/{alpha}/groups", json={"name": "Editors"})).json()
    duplicate = await alice.post(f"orgs/{alpha}/groups", json={"name": "Editors"})
    assert duplicate.status_code == 409
    base = f"orgs/{alpha}/groups/{group['id']}"
    assert (await alice.put(f"{base}/members/{carol_id}")).status_code == 204
    assert (await alice.put(f"{base}/members/{carol_id}")).status_code == 204
    assert (await alice.put(f"{base}/members/{outsider.id}")).status_code == 404
    members = (await alice.get(f"{base}/members")).json()
    assert [item["email"] for item in members] == ["carol@example.com"]
    assert (await alice.get(f"orgs/{alpha}/groups")).json()[0]["member_count"] == 1
    renamed = await alice.patch(base, json={"name": "Writers"})
    assert renamed.json()["name"] == "Writers"
    assert (await alice.delete(f"{base}/members/{carol_id}")).status_code == 204
    assert (await alice.delete(base)).status_code == 204
    assert (await alice.get(f"orgs/{alpha}/groups")).json() == []


async def test_removing_a_member_removes_group_membership(
    new_client: ClientFactory, make_user: MakeUser
) -> None:
    """Group memberships end with the organization membership."""
    alice, alpha, carol_id = await _team(new_client, make_user)
    group = (await alice.post(f"orgs/{alpha}/groups", json={"name": "Editors"})).json()
    await alice.put(f"orgs/{alpha}/groups/{group['id']}/members/{carol_id}")
    assert (await alice.delete(f"orgs/{alpha}/members/{carol_id}")).status_code == 204
    assert (await alice.get(f"orgs/{alpha}/groups/{group['id']}/members")).json() == []


async def test_audit_log_pages_and_hides_personal_data(
    new_client: ClientFactory, make_user: MakeUser
) -> None:
    """Admins page through events with the names of members but without email addresses."""
    alice, alpha, carol_id = await _team(new_client, make_user)
    first = await alice.get(f"orgs/{alpha}/audit", params={"limit": 2})
    assert first.status_code == 200
    body = first.json()
    assert len(body["items"]) == 2
    assert body["next_cursor"]
    rest = (await alice.get(f"orgs/{alpha}/audit", params={"cursor": body["next_cursor"]})).json()
    actions = [item["action"] for item in body["items"] + rest["items"]]
    assert actions == ["invitation.accept", "invitation.create", "organization.create"]
    assert rest["next_cursor"] is None
    assert "@" not in first.text + str(rest)
    assert body["items"][0]["actor_name"] == "Carol"
    await alice.delete(f"orgs/{alpha}/members/{carol_id}")
    later = (await alice.get(f"orgs/{alpha}/audit")).json()["items"]
    assert [item["actor_name"] for item in later] == ["Alice", None, "Alice", "Alice"]
