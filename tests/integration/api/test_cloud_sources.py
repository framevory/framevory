import os
from collections.abc import AsyncIterator
from contextlib import AsyncExitStack
from dataclasses import dataclass
from pathlib import Path
from typing import Any, cast
from urllib.parse import parse_qs, urlparse
from uuid import UUID

import pytest_asyncio
import respx
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from redis.asyncio import Redis
from sqlalchemy import func, select

from framevory.config.schema import (
    ConnectorsConfig,
    FramevoryConfig,
    GoogleDriveConfig,
    MicrosoftConfig,
)
from framevory.config.secrets import SecretResolver
from framevory.db.context import set_worker_context
from framevory.jobs.models import Job
from framevory.media.jobs import INDEX_KIND
from framevory.sources.models import Source
from framevory_api.app import create_app
from framevory_api.services import Services
from integration.fake_cloud import (
    CLIENT_ID,
    CLIENT_SECRET,
    DRIVE,
    GOOGLE_REVOKE,
    GOOGLE_TOKEN,
    GRAPH,
    FakeDrive,
    FakeFile,
    FakeGoogleDrive,
    FakeGraph,
)
from integration.support import (
    ClientFactory,
    MakeUser,
    create_org,
    invite_and_join,
    run_jobs,
    sign_in,
)
from media_files import jpeg

SHARE_LINK = "https://contoso.sharepoint.com/:f:/s/team/projects"
DRIVE_LINK = "https://drive.google.com/drive/folders/g-root?usp=sharing"
MEMBER_ID = "0f8c5a59-4b1e-4c2a-9a55-8d2b4a6f1e01"
DESIGN = "group:google_drive:design@corp.test"
PHOTO = jpeg()


@dataclass
class Cloud:
    """The API with fake Google Drive and Microsoft Graph providers."""

    app: FastAPI
    google: FakeGoogleDrive
    graph: FakeGraph
    router: respx.MockRouter
    clients: ClientFactory

    @property
    def services(self) -> Services:
        """Return the application services."""
        return cast("Services", self.app.state.services)


@pytest_asyncio.fixture
async def cloud(config: FramevoryConfig, migrated: None, redis: Redis) -> AsyncIterator[Cloud]:
    """Run the API with both connectors configured against the fake providers."""
    connectors = ConnectorsConfig(
        google_drive=GoogleDriveConfig(client_id=CLIENT_ID, client_secret_ref="cloud_test"),
        microsoft=MicrosoftConfig(client_id=CLIENT_ID, client_secret_ref="cloud_test"),
        allow_insecure_http=True,
    )
    environ = {**os.environ, "FRAMEVORY_SECRET_CLOUD_TEST": CLIENT_SECRET}
    app = create_app(
        config.model_copy(update={"connectors": connectors}),
        SecretResolver(Path("/nonexistent-secrets"), environ),
    )
    google = FakeGoogleDrive("alice@example.com")
    graph = FakeGraph("alice@example.com", {SHARE_LINK: "ms-root"})
    with respx.mock(assert_all_mocked=True, assert_all_called=False) as router:
        google.install(router)
        graph.install(router)
        async with app.router.lifespan_context(app), AsyncExitStack() as stack:

            def factory() -> AsyncClient:
                client = AsyncClient(
                    transport=ASGITransport(app=app), base_url="http://testserver/api/v1/"
                )
                stack.push_async_callback(client.aclose)
                return client

            yield Cloud(app, google, graph, router, factory)


async def _org(cloud: Cloud, make_user: MakeUser) -> tuple[AsyncClient, str, list[AsyncClient]]:
    """Return the admin, the organization and two viewers of example.com."""
    await make_user("alice@example.com", admin=True)
    alice = cloud.clients()
    await sign_in(alice, "alice@example.com")
    alpha = await create_org(alice, "alpha")
    viewers = []
    for index in range(2):
        email = f"member{index}@example.com"
        await make_user(email)
        viewer = cloud.clients()
        await sign_in(viewer, email)
        await invite_and_join(alice, viewer, alpha, email, "viewer")
        viewers.append(viewer)
    return alice, alpha, viewers


async def _consent(
    client: AsyncClient, fake: FakeDrive, authorize_url: str, **extra: str
) -> dict[str, str]:
    """Grant access at the fake provider and return the query of the final redirect."""
    code, state = fake.oauth.consent(authorize_url)
    callback = await client.get(
        "connectors/oauth/callback", params={"code": code, "state": state, **extra}
    )
    assert callback.status_code == 302
    location = urlparse(callback.headers["location"])
    return {"path": location.path} | {k: v[0] for k, v in parse_qs(location.query).items()}


async def _connect(
    client: AsyncClient, org_id: str, fake: FakeDrive, body: dict[str, Any]
) -> dict[str, str]:
    """Start a connection, grant access and return the redirect query."""
    start = await client.post(f"orgs/{org_id}/sources/connect", json=body)
    assert start.status_code == 200, start.text
    return await _consent(client, fake, start.json()["authorize_url"])


async def _names(client: AsyncClient, org_id: str) -> dict[str, str]:
    """Return the asset names a client sees with their status."""
    page = (await client.get(f"orgs/{org_id}/assets")).json()
    return {item["name"]: item["status"] for item in page["items"]}


async def _present(client: AsyncClient, org_id: str) -> set[str]:
    """Return the names of assets that are not missing."""
    return {name for name, status in (await _names(client, org_id)).items() if status != "missing"}


async def _sync(cloud: Cloud, client: AsyncClient, org_id: str, source_id: str) -> None:
    """Request a scan and run every job."""
    assert (await client.post(f"orgs/{org_id}/sources/{source_id}/sync")).status_code == 202
    await run_jobs(cloud.app)


async def _source(cloud: Cloud, org_id: str, source_id: str) -> Source:
    """Load a source as the worker sees it."""
    async with cloud.services.session_factory() as db, db.begin():
        await set_worker_context(db, UUID(org_id))
        return await db.get_one(Source, UUID(source_id))


async def _index_jobs(cloud: Cloud, org_id: str) -> int:
    """Count the indexing jobs of an organization."""
    async with cloud.services.session_factory() as db, db.begin():
        await set_worker_context(db, UUID(org_id))
        statement = select(func.count()).where(
            Job.tenant_id == UUID(org_id), Job.kind == INDEX_KIND
        )
        return int(await db.scalar(statement) or 0)


def _google_tree(google: FakeGoogleDrive) -> None:
    """Create a folder tree with mixed permissions and files outside it."""
    google.add(FakeFile("g-root", "Shoot", "my-drive", folder=True))
    google.add(
        FakeFile(
            "a",
            "beach.jpg",
            "g-root",
            content=PHOTO,
            permissions=[{"type": "user", "emailAddress": "Member0@example.com"}],
        )
    )
    google.add(
        FakeFile(
            "b",
            "team.jpg",
            "g-root",
            content=PHOTO,
            permissions=[{"type": "group", "emailAddress": "design@corp.test"}],
        )
    )
    google.add(FakeFile("sub", "Day 2", "g-root", folder=True))
    google.add(
        FakeFile(
            "c",
            "deep.jpg",
            "sub",
            content=PHOTO,
            permissions=[
                {"type": "domain", "domain": "example.com", "allowFileDiscovery": True},
                {"type": "anyone", "allowFileDiscovery": False},
            ],
        )
    )
    google.add(FakeFile("doc", "Plan", "g-root", mime_type="application/vnd.google-apps.document"))
    google.add(FakeFile("txt", "notes.txt", "g-root", content=b"notes", mime_type="text/plain"))
    google.add(FakeFile("elsewhere", "Other", "my-drive", folder=True))
    google.add(FakeFile("out", "outside.jpg", "elsewhere", content=PHOTO))


async def test_google_drive_folder_follows_changes_and_upstream_access(
    cloud: Cloud, make_user: MakeUser
) -> None:
    """Files sync from the cursor, keep upstream readers and stop after a revoke."""
    _google_tree(cloud.google)
    alice, alpha, (owner, colleague) = await _org(cloud, make_user)
    assert (await alice.get(f"orgs/{alpha}/connectors")).json() == [
        {"provider": "google_drive", "configured": True},
        {"provider": "microsoft", "configured": True},
    ]
    assert (await owner.get(f"orgs/{alpha}/connectors")).status_code == 403
    start = await alice.post(
        f"orgs/{alpha}/sources/connect",
        json={"provider": "google_drive", "name": "Shoot", "folder_url": DRIVE_LINK},
    )
    query = {k: v[0] for k, v in parse_qs(urlparse(start.json()["authorize_url"]).query).items()}
    assert query["scope"] == "https://www.googleapis.com/auth/drive.readonly"
    assert (query["access_type"], query["prompt"]) == ("offline", "consent")
    assert query["redirect_uri"] == "http://testserver/api/v1/connectors/oauth/callback"
    done = await _consent(alice, cloud.google, start.json()["authorize_url"])
    assert done["path"] == "/org-admin/alpha/sources"
    source_id = done["connected"]
    source = (await alice.get(f"orgs/{alpha}/sources/{source_id}")).json()
    assert (source["kind"], source["permissions"]) == ("google_drive", "upstream")
    assert source["settings"] == {
        "account": "alice@example.com",
        "root_id": "g-root",
        "root_name": "Shoot",
        "drive_id": None,
    }
    stored = await _source(cloud, alpha, source_id)
    (refresh_token,) = cloud.google.oauth.refresh_tokens
    assert stored.credentials is not None
    assert refresh_token.encode() not in stored.credentials
    assert cloud.services.connectors.refresh_token(stored) == refresh_token

    await run_jobs(cloud.app)
    assert await _present(alice, alpha) == {"beach.jpg", "team.jpg", "deep.jpg"}
    assets = (await alice.get(f"orgs/{alpha}/assets")).json()["items"]
    beach = next(item for item in assets if item["name"] == "beach.jpg")
    assert (await alice.get(f"orgs/{alpha}/assets/{beach['id']}/download")).content == PHOTO
    assert await _present(owner, alpha) == {"beach.jpg", "deep.jpg"}
    assert await _present(colleague, alpha) == {"deep.jpg"}
    principals = (await alice.get(f"orgs/{alpha}/sources/{source_id}/principals")).json()
    assert principals == [
        {"principal": "domain:example.com", "files": 1, "group_ids": []},
        {"principal": DESIGN, "files": 1, "group_ids": []},
    ]
    indexed = await _index_jobs(cloud, alpha)

    cloud.google.change("a", name="beach-day.jpg", permissions=[])
    cloud.google.change("b", content=jpeg(quality=60))
    cloud.google.change("c", trashed=True)
    cloud.google.add(FakeFile("new", "Day 3", "g-root", folder=True))
    cloud.google.add(
        FakeFile(
            "n",
            "new.jpg",
            "new",
            content=PHOTO,
            permissions=[{"type": "anyone", "allowFileDiscovery": True}],
        )
    )
    cloud.google.change("out", parent="g-root")
    await _sync(cloud, alice, alpha, source_id)
    names = await _names(alice, alpha)
    assert names["deep.jpg"] == "missing"
    assert await _present(alice, alpha) == {"beach-day.jpg", "team.jpg", "new.jpg", "outside.jpg"}
    assert await _index_jobs(cloud, alpha) == indexed + 3
    assert await _present(owner, alpha) == {"new.jpg"}

    cloud.google.expire_cursors()
    cloud.google.change("sub", trashed=True)
    cloud.google.add(FakeFile("late", "late.jpg", "g-root", content=PHOTO))
    cloud.google.throttle = 1
    await _sync(cloud, alice, alpha, source_id)
    assert await _present(alice, alpha) == {
        "beach-day.jpg",
        "team.jpg",
        "new.jpg",
        "outside.jpg",
        "late.jpg",
    }

    cloud.google.oauth.revoke_all()
    await _sync(cloud, alice, alpha, source_id)
    failed = (await alice.get(f"orgs/{alpha}/sources/{source_id}")).json()
    assert (failed["status"], failed["last_error_code"]) == ("error", "credentials_revoked")
    problem = {
        "id": source_id,
        "kind": "google_drive",
        "name": failed["name"],
        "error_code": "credentials_revoked",
    }
    assert (await alice.get(f"orgs/{alpha}/home")).json()["source_problems"] == [problem]
    assert (await owner.get(f"orgs/{alpha}/home")).json()["source_problems"] == []

    reconnect = await alice.post(f"orgs/{alpha}/sources/{source_id}/reconnect")
    assert (await _consent(alice, cloud.google, reconnect.json()["authorize_url"]))[
        "connected"
    ] == source_id
    restored = (await alice.get(f"orgs/{alpha}/sources/{source_id}")).json()
    assert (restored["status"], restored["last_error_code"]) == ("active", None)
    (current,) = cloud.google.oauth.refresh_tokens
    assert (await alice.delete(f"orgs/{alpha}/sources/{source_id}")).status_code == 204
    assert cloud.google.oauth.revoked == [current]

    for call in cloud.router.calls:
        request = call.request
        if request.method != "GET":
            assert str(request.url) in (GOOGLE_TOKEN, GOOGLE_REVOKE)
        if request.url.host == "www.googleapis.com":
            assert str(request.url).startswith(DRIVE)


def _graph_tree(graph: FakeGraph) -> None:
    """Create a library folder with a user grant, a group grant and a sharing link."""
    graph.mails[MEMBER_ID] = "member0@example.com"
    graph.add(FakeFile("ms-root", "Projects", "ms-top", folder=True))
    graph.add(
        FakeFile(
            "m1",
            "a.jpg",
            "ms-root",
            content=PHOTO,
            permissions=[{"roles": ["read"], "grantedToV2": {"user": {"id": MEMBER_ID}}}],
        )
    )
    graph.add(
        FakeFile(
            "m2",
            "b.jpg",
            "ms-root",
            content=PHOTO,
            permissions=[{"roles": ["read"], "grantedToV2": {"group": {"id": "G-1"}}}],
        )
    )
    graph.add(
        FakeFile(
            "m3",
            "c.jpg",
            "ms-root",
            content=PHOTO,
            permissions=[{"roles": ["read"], "link": {"scope": "organization"}}],
        )
    )


async def test_microsoft_folder_follows_delta_and_rotates_tokens(
    cloud: Cloud, make_user: MakeUser
) -> None:
    """Graph items sync from delta links, downloads drop the token and rotation is stored."""
    _graph_tree(cloud.graph)
    alice, alpha, (owner, colleague) = await _org(cloud, make_user)
    done = await _connect(
        alice,
        alpha,
        cloud.graph,
        {"provider": "microsoft", "name": "Projects", "folder_url": SHARE_LINK},
    )
    source_id = done["connected"]
    source = (await alice.get(f"orgs/{alpha}/sources/{source_id}")).json()
    assert source["settings"]["drive_id"] == "b!fake-drive"
    await run_jobs(cloud.app)
    assert await _present(alice, alpha) == {"a.jpg", "b.jpg", "c.jpg"}
    assets = (await alice.get(f"orgs/{alpha}/assets")).json()["items"]
    first = next(item for item in assets if item["name"] == "a.jpg")
    assert (await alice.get(f"orgs/{alpha}/assets/{first['id']}/download")).content == PHOTO
    assert await _present(owner, alpha) == {"a.jpg"}
    assert await _present(colleague, alpha) == set()

    group = (await alice.post(f"orgs/{alpha}/groups", json={"name": "Team"})).json()
    colleague_id = (await colleague.get("me")).json()["id"]
    await alice.put(f"orgs/{alpha}/groups/{group['id']}/members/{colleague_id}")
    mapped = await alice.put(
        f"orgs/{alpha}/groups/{group['id']}/principals",
        json={"principals": ["group:microsoft:g-1"]},
    )
    assert mapped.status_code == 200
    assert await _present(colleague, alpha) == {"b.jpg"}
    principals = await alice.get(f"orgs/{alpha}/sources/{source_id}/principals")
    assert principals.json() == [
        {"principal": "group:microsoft:g-1", "files": 1, "group_ids": [group["id"]]}
    ]
    assert (await colleague.get(f"orgs/{alpha}/sources/{source_id}/principals")).status_code == 403

    cloud.graph.oauth.access_tokens.clear()
    cloud.graph.change("m1", name="renamed.jpg")
    cloud.graph.change("m2", deleted=True)
    cloud.graph.add(FakeFile("mf", "New", "ms-root", folder=True))
    cloud.graph.add(FakeFile("m4", "d.jpg", "mf", content=PHOTO))
    await _sync(cloud, alice, alpha, source_id)
    assert await _present(alice, alpha) == {"renamed.jpg", "c.jpg", "d.jpg"}
    (rotated,) = cloud.graph.oauth.refresh_tokens
    stored = await _source(cloud, alpha, source_id)
    assert cloud.services.connectors.refresh_token(stored) == rotated

    cloud.graph.expire_cursors()
    cloud.graph.change("m3", deleted=True)
    await _sync(cloud, alice, alpha, source_id)
    assert await _present(alice, alpha) == {"renamed.jpg", "d.jpg"}
    for call in cloud.router.calls:
        if call.request.url.host == "graph.microsoft.com":
            assert call.request.method == "GET"
            assert str(call.request.url).startswith(GRAPH)


async def test_connect_flow_is_single_use_and_bound_to_its_admin(
    cloud: Cloud, make_user: MakeUser
) -> None:
    """Another user, a second use, a provider error and an unknown folder create nothing."""
    _google_tree(cloud.google)
    alice, alpha, (owner, _) = await _org(cloud, make_user)
    await make_user("bob@example.com")
    bob = cloud.clients()
    await sign_in(bob, "bob@example.com")
    await invite_and_join(alice, bob, alpha, "bob@example.com", "admin")
    body = {"provider": "google_drive", "name": "Shoot", "folder_url": DRIVE_LINK}
    assert (await owner.post(f"orgs/{alpha}/sources/connect", json=body)).status_code == 403

    start = await alice.post(f"orgs/{alpha}/sources/connect", json=body)
    code, state = cloud.google.oauth.consent(start.json()["authorize_url"])
    stolen = await bob.get("connectors/oauth/callback", params={"code": code, "state": state})
    assert "connect_error=connect_failed" in stolen.headers["location"]
    reused = await alice.get("connectors/oauth/callback", params={"code": code, "state": state})
    assert "connect_error=connect_failed" in reused.headers["location"]
    anonymous = await cloud.clients().get("connectors/oauth/callback", params={"state": state})
    assert anonymous.headers["location"] == "http://testserver/login"

    start = await alice.post(f"orgs/{alpha}/sources/connect", json=body)
    denied = await _consent(alice, cloud.google, start.json()["authorize_url"], error="denied")
    assert (denied["path"], denied["connect_error"]) == (
        "/org-admin/alpha/sources",
        "connect_failed",
    )

    missing = await _connect(alice, alpha, cloud.google, {**body, "folder_url": "no-such-folder"})
    assert missing["connect_error"] == "folder_not_found"
    not_folder = await _connect(alice, alpha, cloud.google, {**body, "folder_url": "a"})
    assert not_folder["connect_error"] == "folder_not_found"
    assert (await alice.get(f"orgs/{alpha}/sources")).json() == []

    assert "connected" in await _connect(alice, alpha, cloud.google, body)
    taken = await alice.post(f"orgs/{alpha}/sources/connect", json=body)
    assert (taken.status_code, taken.json()["code"]) == (409, "source_name_taken")


async def test_unconfigured_connectors_are_refused(
    storage_client: ClientFactory, make_user: MakeUser
) -> None:
    """Without an OAuth app the providers are listed as not configured and refuse to connect."""
    await make_user("alice@example.com", admin=True)
    alice = storage_client()
    await sign_in(alice, "alice@example.com")
    alpha = await create_org(alice, "alpha")
    assert (await alice.get(f"orgs/{alpha}/connectors")).json() == [
        {"provider": "google_drive", "configured": False},
        {"provider": "microsoft", "configured": False},
    ]
    refused = await alice.post(
        f"orgs/{alpha}/sources/connect",
        json={"provider": "microsoft", "name": "Projects", "folder_url": SHARE_LINK},
    )
    assert (refused.status_code, refused.json()["code"]) == (422, "connector_not_configured")


async def test_entered_app_replaces_the_configured_one(cloud: Cloud, make_user: MakeUser) -> None:
    """An instance admin changes the app without a restart and never reads its secret."""
    _google_tree(cloud.google)
    alice, alpha, (viewer, _) = await _org(cloud, make_user)
    redirect = "http://testserver/api/v1/connectors/oauth/callback"
    configured = (await alice.get("admin/connectors")).json()
    assert configured["redirect_uri"] == redirect
    assert configured["apps"][0] == {
        "provider": "google_drive",
        "origin": "config",
        "client_id": CLIENT_ID,
        "tenant": None,
    }
    assert configured["apps"][1]["tenant"] == "organizations"
    app = "admin/connectors/google_drive"
    assert (await viewer.get("admin/connectors")).status_code == 403
    assert (await viewer.put(app, json={"client_id": "x"})).status_code == 403
    missing = await alice.put(app, json={"client_id": CLIENT_ID})
    assert (missing.status_code, missing.json()["code"]) == (422, "client_secret_required")
    with_tenant = {"client_id": CLIENT_ID, "client_secret": "s", "tenant": "contoso.com"}
    assert (await alice.put(app, json=with_tenant)).status_code == 422

    wrong = await alice.put(app, json={"client_id": CLIENT_ID, "client_secret": "wrong-secret"})
    assert wrong.json() == {
        "provider": "google_drive",
        "origin": "database",
        "client_id": CLIENT_ID,
        "tenant": None,
    }
    body = {"provider": "google_drive", "name": "Shoot", "folder_url": DRIVE_LINK}
    refused = await _connect(alice, alpha, cloud.google, body)
    assert refused["connect_error"] == "connector_app_refused"
    right = {"client_id": CLIENT_ID, "client_secret": CLIENT_SECRET}
    assert (await alice.put(app, json=right)).status_code == 200
    assert (await alice.put(app, json={"client_id": CLIENT_ID})).status_code == 200
    source_id = (await _connect(alice, alpha, cloud.google, body))["connected"]
    await run_jobs(cloud.app)
    assert await _present(alice, alpha) == {"beach.jpg", "team.jpg", "deep.jpg"}
    assert (await alice.post(f"orgs/{alpha}/sources/{source_id}/test")).status_code == 204

    changed = await alice.put(app, json={"client_id": "another-client"})
    assert (changed.status_code, changed.json()["code"]) == (422, "client_secret_required")
    assert (await alice.delete(app)).status_code == 204
    assert (await alice.delete(app)).status_code == 404
    assert (await alice.get("admin/connectors")).json() == configured
    events = (await alice.get("admin/audit")).json()["items"]
    actions = [event["action"] for event in events]
    assert actions.count("connector.app.set") == 3
    assert actions.count("connector.app.delete") == 1
    assert CLIENT_SECRET not in str(events)


async def test_entered_app_connects_an_instance_without_configuration(
    storage_client: ClientFactory, make_user: MakeUser
) -> None:
    """A provider becomes available as soon as its app is entered."""
    await make_user("alice@example.com", admin=True)
    alice = storage_client()
    await sign_in(alice, "alice@example.com")
    alpha = await create_org(alice, "alpha")
    entered = await alice.put(
        "admin/connectors/microsoft",
        json={"client_id": "entered", "client_secret": "s", "tenant": "contoso.com"},
    )
    assert entered.status_code == 200, entered.text
    assert (await alice.get(f"orgs/{alpha}/connectors")).json() == [
        {"provider": "google_drive", "configured": False},
        {"provider": "microsoft", "configured": True},
    ]
    start = await alice.post(
        f"orgs/{alpha}/sources/connect",
        json={"provider": "microsoft", "name": "Projects", "folder_url": SHARE_LINK},
    )
    url = urlparse(start.json()["authorize_url"])
    assert (url.netloc, url.path) == (
        "login.microsoftonline.com",
        "/contoso.com/oauth2/v2.0/authorize",
    )
    assert parse_qs(url.query)["client_id"] == ["entered"]
