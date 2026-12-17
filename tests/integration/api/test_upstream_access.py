from pathlib import Path
from typing import cast
from uuid import UUID

from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import update

from framevory.db.context import set_worker_context
from framevory.sources.models import AssetPrincipal, Source
from framevory_api.services import Services
from integration.support import (
    ClientFactory,
    MakeUser,
    create_org,
    invite_and_join,
    run_jobs,
    sign_in,
)

JPEG = b"\xff\xd8\xff\xe0" + b"j" * 200
DESIGN = "group:google_drive:design@corp.test"
READERS = {
    "own.jpg": ["email:member0@example.com"],
    "team.jpg": [DESIGN],
    "domain.jpg": ["domain:example.com"],
    "public.jpg": ["anyone"],
    "nobody.jpg": ["group:microsoft:7d1c0d5e-unmapped"],
}


async def _names(client: AsyncClient, org_id: str) -> set[str]:
    """Return the names of the assets a client sees."""
    return {item["name"] for item in (await client.get(f"orgs/{org_id}/assets")).json()["items"]}


async def _upstream_source(app: FastAPI, org_id: str, source_id: str, admin: AsyncClient) -> None:
    """Turn on upstream permissions for a source and record the readers of each file."""
    services = cast("Services", app.state.services)
    items = (await admin.get(f"orgs/{org_id}/assets")).json()["items"]
    ids = {item["name"]: UUID(item["id"]) for item in items}
    async with services.session_factory() as db, db.begin():
        await set_worker_context(db, UUID(org_id))
        await db.execute(
            update(Source).where(Source.id == UUID(source_id)).values(upstream_acl=True)
        )
        db.add_all(
            AssetPrincipal(tenant_id=UUID(org_id), asset_id=ids[name], principal=principal)
            for name, principals in READERS.items()
            for principal in principals
        )


async def test_upstream_permissions_decide_member_access(
    storage_app: FastAPI, storage_client: ClientFactory, make_user: MakeUser, media_root: Path
) -> None:
    """Members see files their account, domain, anyone or mapped groups may read upstream."""
    for name in READERS:
        (media_root / name).write_bytes(JPEG)
    await make_user("alice@example.com", admin=True)
    alice = storage_client()
    await sign_in(alice, "alice@example.com")
    alpha = await create_org(alice, "alpha")
    members = []
    for index in range(2):
        email = f"member{index}@example.com"
        await make_user(email)
        member = storage_client()
        await sign_in(member, email)
        await invite_and_join(alice, member, alpha, email, "viewer")
        members.append(member)
    owner, colleague = members
    source = await alice.post(
        f"orgs/{alpha}/sources", json={"kind": "local", "name": "Drive", "root_id": "media"}
    )
    await run_jobs(storage_app)
    await _upstream_source(storage_app, alpha, source.json()["id"], alice)

    assert await _names(alice, alpha) == set(READERS)
    assert await _names(owner, alpha) == {"own.jpg", "domain.jpg", "public.jpg"}
    assert await _names(colleague, alpha) == {"domain.jpg", "public.jpg"}
    team = next(
        i
        for i in (await alice.get(f"orgs/{alpha}/assets")).json()["items"]
        if i["name"] == "team.jpg"
    )
    assert (await colleague.get(f"orgs/{alpha}/assets/{team['id']}")).status_code == 404

    group = (await alice.post(f"orgs/{alpha}/groups", json={"name": "Design"})).json()
    colleague_id = (await colleague.get("me")).json()["id"]
    await alice.put(f"orgs/{alpha}/groups/{group['id']}/members/{colleague_id}")
    path = f"orgs/{alpha}/groups/{group['id']}/principals"
    mapped = await alice.put(path, json={"principals": [DESIGN.upper(), DESIGN]})
    assert mapped.json() == {"principals": [DESIGN]}
    assert (await alice.get(path)).json() == {"principals": [DESIGN]}
    assert await _names(colleague, alpha) == {"team.jpg", "domain.jpg", "public.jpg"}
    assert (await colleague.get(f"orgs/{alpha}/assets/{team['id']}")).status_code == 200
    assert await _names(owner, alpha) == {"own.jpg", "domain.jpg", "public.jpg"}

    refused = await colleague.put(path, json={"principals": []})
    assert refused.status_code == 403
    for principal in ("email:member1@example.com", "anyone", "group:dropbox:x"):
        invalid = await alice.put(path, json={"principals": [principal]})
        assert invalid.status_code == 422
    assert (await alice.put(path, json={"principals": []})).json() == {"principals": []}
    assert await _names(colleague, alpha) == {"domain.jpg", "public.jpg"}


async def test_group_principals_stay_inside_their_organization(
    storage_client: ClientFactory, make_user: MakeUser
) -> None:
    """An admin of another organization cannot read or change a group's principals."""
    await make_user("alice@example.com", admin=True)
    alice = storage_client()
    await sign_in(alice, "alice@example.com")
    alpha = await create_org(alice, "alpha")
    group = (await alice.post(f"orgs/{alpha}/groups", json={"name": "Design"})).json()
    await alice.put(f"orgs/{alpha}/groups/{group['id']}/principals", json={"principals": [DESIGN]})
    await make_user("bob@example.com")
    bob = storage_client()
    await sign_in(bob, "bob@example.com")
    beta = await create_org(alice, "beta")
    await invite_and_join(alice, bob, beta, "bob@example.com", "admin")
    for org in (alpha, beta):
        path = f"orgs/{org}/groups/{group['id']}/principals"
        assert (await bob.get(path)).status_code == 404
        assert (await bob.put(path, json={"principals": []})).status_code == 404
    kept = await alice.get(f"orgs/{alpha}/groups/{group['id']}/principals")
    assert kept.json() == {"principals": [DESIGN]}
