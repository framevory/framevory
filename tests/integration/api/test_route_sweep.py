import re
from collections.abc import Iterator, Mapping
from typing import Any
from uuid import uuid4

from fastapi import FastAPI
from httpx import AsyncClient, Response

from framevory_api.cookies import CSRF_HEADER
from integration.support import (
    ClientFactory,
    MakeUser,
    content_digest,
    create_org,
    invite_and_join,
    run_jobs,
    sign_in,
    start_upload,
    upload_file,
)
from media_files import jpeg

PREFIX = "/api/v1/"
UNSAFE = frozenset({"POST", "PUT", "PATCH", "DELETE"})
METHODS = UNSAFE | {"GET"}
_PARAM = re.compile(r"{(\w+)}")
FIXED = {"number": "1", "task": "vision", "provider_id": "corp", "provider": "google_drive"}
PART = b"part"
OCTETS = "application/octet-stream"
IDEMPOTENT = {("DELETE", "/api/v1/orgs/{org_id}/favorites/{asset_id}"): 204}
TOKEN_ROUTES = f"{PREFIX}provisioning/"
PUBLIC = {
    ("GET", "/api/v1/about"): 200,
    ("GET", "/api/v1/health"): 200,
    ("GET", "/api/v1/setup/status"): 200,
    ("POST", "/api/v1/setup/complete"): 422,
    ("POST", "/api/v1/auth/login"): 422,
    ("GET", "/api/v1/auth/oidc/providers"): 200,
    ("GET", "/api/v1/auth/oidc/{provider_id}/start"): 404,
    ("GET", "/api/v1/auth/oidc/{provider_id}/callback"): 302,
    ("POST", "/api/v1/auth/password-reset/complete"): 422,
    ("POST", "/api/v1/invitations/preview"): 422,
    ("POST", "/api/v1/invitations/accept"): 422,
    ("GET", "/api/v1/connectors/oauth/callback"): 302,
    ("POST", "/api/v1/public/shares/session"): 422,
    ("DELETE", "/api/v1/public/shares/session"): 204,
}
BODIES: dict[str, dict[str, Any]] = {
    "/assets/{asset_id}": {"caption": "Taken", "revision": 1},
    "/assets/remove": {"asset_ids": [str(uuid4())]},
    "/collections/{collection_id}": {"name": "Taken"},
    "/collections/{collection_id}/assets": {"asset_ids": [str(uuid4())]},
    "/collections/{collection_id}/access": {"restricted": False, "group_ids": []},
    "/events/{event_id}": {"name": "Taken"},
    "/events/{event_id}/confirm": {"name": "Taken"},
    "/groups/{group_id}": {"name": "Taken"},
    "/groups/{group_id}/principals": {"principals": []},
    "/members/{user_id}": {"role": "viewer"},
    "/people/{person_id}": {"name": "Taken"},
    "/sources/{source_id}": {"name": "Taken"},
}


def routes(app: FastAPI) -> Iterator[tuple[str, str]]:
    """Yield the method and path template of every API route in the OpenAPI document."""
    for path, operations in sorted(app.openapi()["paths"].items()):
        for method in sorted(operations):
            if method.upper() in METHODS:
                yield method.upper(), path


def fill(path: str, values: Mapping[str, str]) -> str:
    """Replace path parameters with given values, fixed values or random ids."""
    return _PARAM.sub(lambda m: values.get(m[1]) or FIXED.get(m[1]) or str(uuid4()), path)


async def call(client: AsyncClient, method: str, template: str, path: str) -> Response:
    """Send a request with a valid-looking JSON body for unsafe methods."""
    if template.endswith("/parts/{number}"):
        headers = {"Content-Digest": content_digest(PART), "Content-Type": OCTETS}
        return await client.put(path.removeprefix(PREFIX), content=PART, headers=headers)
    body = None
    if method in UNSAFE:
        body = next((v for k, v in BODIES.items() if template.endswith(k)), {})
    return await client.request(method, path.removeprefix(PREFIX), json=body)


async def _tenants(
    new_client: ClientFactory, make_user: MakeUser
) -> tuple[AsyncClient, str, AsyncClient, str]:
    """Create alpha and beta, each with its own instance admin."""
    await make_user("alice@example.com", admin=True)
    await make_user("bruno@example.com", admin=True)
    alice, bruno = new_client(), new_client()
    await sign_in(alice, "alice@example.com")
    await sign_in(bruno, "bruno@example.com")
    return alice, await create_org(alice, "alpha"), bruno, await create_org(bruno, "beta")


async def test_private_routes_need_a_session(api_app: FastAPI, client: AsyncClient) -> None:
    """Every route outside the public list answers 401 without a session."""
    wrong = []
    for method, template in routes(api_app):
        response = await call(client, method, template, fill(template, {}))
        expected = PUBLIC.get((method, template), 401)
        if response.status_code != expected:
            wrong.append(f"{method} {template}: {response.status_code}")
    assert not wrong, "; ".join(wrong)


async def test_unsafe_routes_need_the_csrf_header(
    api_app: FastAPI, new_client: ClientFactory, make_user: MakeUser
) -> None:
    """A signed-in browser without the CSRF header changes nothing through any route."""
    alice, alpha, _, _ = await _tenants(new_client, make_user)
    del alice.headers[CSRF_HEADER]
    wrong = []
    for method, template in routes(api_app):
        if method in UNSAFE and (method, template) not in PUBLIC:
            response = await call(alice, method, template, fill(template, {"org_id": alpha}))
            expected = (
                (401, "not_authenticated")
                if template.startswith(TOKEN_ROUTES)
                else (403, "csrf_failed")
            )
            if (response.status_code, response.json().get("code")) != expected:
                wrong.append(f"{method} {template}: {response.status_code}")
    assert not wrong, "; ".join(wrong)


async def test_non_members_find_no_organization_route(
    api_app: FastAPI, new_client: ClientFactory, make_user: MakeUser
) -> None:
    """Every organization route answers 404 to an instance admin who is not a member."""
    alice, _, _, beta = await _tenants(new_client, make_user)
    wrong = []
    for method, template in routes(api_app):
        if "{org_id}" in template:
            response = await call(alice, method, template, fill(template, {"org_id": beta}))
            if response.status_code != 404:
                wrong.append(f"{method} {template}: {response.status_code}")
    assert not wrong, "; ".join(wrong)


async def test_admin_routes_refuse_other_users(
    api_app: FastAPI, new_client: ClientFactory, make_user: MakeUser
) -> None:
    """Instance administration answers 403 to organization admins."""
    alice, alpha, _, _ = await _tenants(new_client, make_user)
    await make_user("carol@example.com")
    carol = new_client()
    await sign_in(carol, "carol@example.com")
    await invite_and_join(alice, carol, alpha, "carol@example.com", "admin")
    wrong = []
    for method, template in routes(api_app):
        if template.startswith(f"{PREFIX}admin/"):
            response = await call(carol, method, template, fill(template, {}))
            if response.status_code != 403:
                wrong.append(f"{method} {template}: {response.status_code}")
    assert not wrong, "; ".join(wrong)


async def _enable_people(admin: AsyncClient, org_id: str) -> None:
    """Turn on people tags, so that people routes reach their lookups."""
    policies = (await admin.get(f"orgs/{org_id}/policies")).json()
    await admin.put(f"orgs/{org_id}/policies", json={**policies, "people_tags_enabled": True})


async def _beta_ids(app: FastAPI, bruno: AsyncClient, beta: str) -> dict[str, str]:
    """Create one resource of each kind in beta and return their ids by path parameter."""
    base = f"orgs/{beta}"
    await _enable_people(bruno, beta)
    asset = await upload_file(bruno, beta, "beta.jpg", jpeg())
    pending = await start_upload(bruno, beta, "later.jpg", jpeg(), key="upload-key-0002")
    await run_jobs(app)
    asset = (await bruno.get(f"{base}/uploads/{asset['id']}")).json()
    collection = (await bruno.post(f"{base}/collections", json={"name": "Beta"})).json()
    share = await bruno.post(
        f"{base}/shares",
        json={
            "target_type": "collection",
            "target_id": collection["id"],
            "expires_in_days": 7,
            "password": "share password 2026",
        },
    )
    invitation = await bruno.post(
        f"{base}/invitations", json={"email": "dora@example.com", "role": "viewer"}
    )
    ids = {
        "asset_id": asset["asset_id"],
        "upload_id": pending["id"],
        "collection_id": collection["id"],
        "share_id": share.json()["id"],
        "invitation_id": invitation.json()["invitation"]["id"],
        "group_id": (await bruno.post(f"{base}/groups", json={"name": "Beta"})).json()["id"],
        "event_id": (await bruno.post(f"{base}/events", json={"name": "Beta"})).json()["id"],
        "person_id": (await bruno.post(f"{base}/people", json={"name": "Beta"})).json()["id"],
        "source_id": (await bruno.get(f"{base}/sources")).json()[0]["id"],
        "job_id": (await bruno.get(f"{base}/jobs")).json()["items"][0]["id"],
        "user_id": (await bruno.get(f"{base}/members")).json()[0]["user_id"],
    }
    assert all(isinstance(value, str) for value in ids.values()), ids
    return ids


async def _snapshot(bruno: AsyncClient, beta: str) -> dict[str, int]:
    """Count the resources of beta that a cross-tenant request could change."""
    counts = {}
    for name in ("assets", "collections", "shares", "invitations", "groups", "events", "people"):
        body = (await bruno.get(f"orgs/{beta}/{name}")).json()
        counts[name] = len(body["items"] if isinstance(body, dict) else body)
    return counts


async def test_ids_of_another_tenant_resolve_nowhere(
    storage_app: FastAPI, storage_client: ClientFactory, make_user: MakeUser
) -> None:
    """Every route answers 404 for ids of another organization and changes nothing there."""
    alice, alpha, bruno, beta = await _tenants(storage_client, make_user)
    ids = await _beta_ids(storage_app, bruno, beta)
    await _enable_people(alice, alpha)
    before = await _snapshot(bruno, beta)
    wrong = []
    for method, template in routes(storage_app):
        names = set(_PARAM.findall(template))
        if "org_id" in names and names & ids.keys():
            path = fill(template, {**ids, "org_id": alpha})
            response = await call(alice, method, template, path)
            if response.status_code != IDEMPOTENT.get((method, template), 404):
                wrong.append(f"{method} {template}: {response.status_code}")
    assert not wrong, "; ".join(wrong)
    assert await _snapshot(bruno, beta) == before
    download = await bruno.get(f"orgs/{beta}/assets/{ids['asset_id']}/download")
    assert download.status_code == 200
