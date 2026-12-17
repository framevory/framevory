from httpx import AsyncClient

from integration.support import ClientFactory, MakeUser, create_org, invite_and_join, sign_in


async def _two_tenants(
    new_client: ClientFactory, make_user: MakeUser
) -> tuple[AsyncClient, str, AsyncClient, str]:
    """Create organizations alpha and beta, each with its own admin."""
    await make_user("alice@example.com", admin=True)
    await make_user("bruno@example.com", admin=True)
    alice, bruno = new_client(), new_client()
    await sign_in(alice, "alice@example.com")
    await sign_in(bruno, "bruno@example.com")
    alpha = await create_org(alice, "alpha")
    beta = await create_org(bruno, "beta")
    return alice, alpha, bruno, beta


async def test_members_see_only_their_organizations(
    new_client: ClientFactory, make_user: MakeUser
) -> None:
    """Listing returns only organizations with a membership, even for instance admins."""
    alice, alpha, _, _ = await _two_tenants(new_client, make_user)
    listed = (await alice.get("orgs")).json()
    assert [item["id"] for item in listed] == [alpha]
    assert listed[0]["role"] == "admin"


async def test_other_tenant_resources_are_hidden(
    new_client: ClientFactory, make_user: MakeUser
) -> None:
    """Every organization route answers 404 for a non-member, including instance admins."""
    alice, _, bruno, beta = await _two_tenants(new_client, make_user)
    group = await bruno.post(f"orgs/{beta}/groups", json={"name": "Editors"})
    assert group.status_code == 201
    for path in (
        f"orgs/{beta}",
        f"orgs/{beta}/members",
        f"orgs/{beta}/invitations",
        f"orgs/{beta}/groups",
        f"orgs/{beta}/groups/{group.json()['id']}/members",
        f"orgs/{beta}/audit",
    ):
        response = await alice.get(path)
        assert response.status_code == 404, path
        assert response.json()["code"] == "not_found"
    invite = await alice.post(
        f"orgs/{beta}/invitations", json={"email": "x@example.com", "role": "admin"}
    )
    assert invite.status_code == 404
    rename = await alice.patch(f"orgs/{beta}", json={"name": "Taken over"})
    assert rename.status_code == 404


async def test_ids_from_another_tenant_do_not_resolve(
    new_client: ClientFactory, make_user: MakeUser
) -> None:
    """A group id from beta is not found under alpha's path."""
    alice, alpha, bruno, beta = await _two_tenants(new_client, make_user)
    beta_group = (await bruno.post(f"orgs/{beta}/groups", json={"name": "Editors"})).json()
    response = await alice.patch(f"orgs/{alpha}/groups/{beta_group['id']}", json={"name": "Mine"})
    assert response.status_code == 404
    deleted = await alice.delete(f"orgs/{alpha}/groups/{beta_group['id']}")
    assert deleted.status_code == 404
    assert (await bruno.get(f"orgs/{beta}/groups")).json()[0]["name"] == "Editors"


async def test_removed_member_loses_access_immediately(
    new_client: ClientFactory, make_user: MakeUser
) -> None:
    """Revoking a membership hides the organization on the next request."""
    alice, alpha, _, _ = await _two_tenants(new_client, make_user)
    member = await make_user("carol@example.com")
    carol = new_client()
    await sign_in(carol, "carol@example.com")
    await invite_and_join(alice, carol, alpha, "carol@example.com", "viewer")
    assert (await carol.get(f"orgs/{alpha}")).status_code == 200
    assert (await alice.delete(f"orgs/{alpha}/members/{member.id}")).status_code == 204
    assert (await carol.get(f"orgs/{alpha}")).status_code == 404
    assert (await carol.get("orgs")).json() == []


async def test_viewer_cannot_administer(new_client: ClientFactory, make_user: MakeUser) -> None:
    """Viewers can read members but cannot invite, manage groups or read the audit log."""
    alice, alpha, _, _ = await _two_tenants(new_client, make_user)
    await make_user("carol@example.com")
    carol = new_client()
    await sign_in(carol, "carol@example.com")
    await invite_and_join(alice, carol, alpha, "carol@example.com", "viewer")
    assert (await carol.get(f"orgs/{alpha}/members")).status_code == 200
    refused = [
        await carol.post(
            f"orgs/{alpha}/invitations", json={"email": "d@example.com", "role": "viewer"}
        ),
        await carol.post(f"orgs/{alpha}/groups", json={"name": "Mine"}),
        await carol.get(f"orgs/{alpha}/audit"),
        await carol.patch(f"orgs/{alpha}", json={"name": "Renamed"}),
    ]
    assert [response.status_code for response in refused] == [403, 403, 403, 403]


async def test_regular_user_cannot_create_organization(
    client: AsyncClient, make_user: MakeUser
) -> None:
    """With invitation-only registration only instance admins create organizations."""
    await make_user("carol@example.com")
    await sign_in(client, "carol@example.com")
    response = await client.post("orgs", json={"name": "Mine", "slug": "mine"})
    assert response.status_code == 403
