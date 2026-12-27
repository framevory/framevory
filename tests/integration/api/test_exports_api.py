import io
import json
import zipfile
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, cast
from uuid import UUID

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import update

from framevory.common.clock import utcnow
from framevory.db.context import set_worker_context
from framevory.exports.models import OrganizationExport
from framevory.exports.service import DOCUMENT_NAME, EXPIRE_KIND
from framevory.jobs.handlers import maintenance_job
from framevory.provisioning.models import TokenScope
from framevory.storage.ports import ObjectNotFoundError
from framevory_api.services import Services
from integration.support import (
    ClientFactory,
    MakeUser,
    create_org,
    invite_and_join,
    run_jobs,
    sign_in,
    upload_file,
)
from media_files import jpeg, picture

PHOTO = jpeg(picture())


def _services(app: FastAPI) -> Services:
    """Return the services of a running test application."""
    return cast("Services", app.state.services)


async def _alpha(clients: ClientFactory, make_user: MakeUser) -> tuple[AsyncClient, str]:
    """Return the admin of alpha, created by an instance admin, and the organization id."""
    await make_user("alice@example.com", admin=True)
    alice = clients()
    await sign_in(alice, "alice@example.com")
    return alice, await create_org(alice, "alpha")


async def _ready_export(app: FastAPI, client: AsyncClient, org_id: str) -> dict[str, Any]:
    """Start an export, run the worker and return the finished export."""
    started = await client.post(f"orgs/{org_id}/exports")
    assert started.status_code == 202, started.text
    await run_jobs(app)
    (export,) = [
        item
        for item in (await client.get(f"orgs/{org_id}/exports")).json()
        if item["id"] == started.json()["id"]
    ]
    assert export["status"] == "ready", export
    return cast("dict[str, Any]", export)


async def _actions(client: AsyncClient, org_id: str) -> list[dict[str, Any]]:
    """Return the audit events of an organization, newest first."""
    return cast("list[dict[str, Any]]", (await client.get(f"orgs/{org_id}/audit")).json()["items"])


async def test_admins_export_uploads_and_metadata(
    storage_app: FastAPI,
    storage_client: ClientFactory,
    make_user: MakeUser,
    media_root: Path,
) -> None:
    """The archive holds uploaded originals and a document that lists every asset."""
    (media_root / "shelf.jpg").write_bytes(jpeg(picture(200, 100)))
    alice, alpha = await _alpha(storage_client, make_user)
    await make_user("eddie@example.com")
    eddie = storage_client()
    await sign_in(eddie, "eddie@example.com")
    await invite_and_join(alice, eddie, alpha, "eddie@example.com", "editor")
    source = await alice.post(
        f"orgs/{alpha}/sources", json={"kind": "local", "name": "Media", "root_id": "media"}
    )
    assert source.status_code == 201, source.text
    await upload_file(alice, alpha, "fair.jpg", PHOTO)
    await run_jobs(storage_app)
    listing = (await alice.get(f"orgs/{alpha}/assets")).json()["items"]
    assets = {item["name"]: item for item in listing}
    fair = assets["fair.jpg"]
    captioned = await alice.patch(
        f"orgs/{alpha}/assets/{fair['id']}",
        json={"revision": 1, "caption": "Harbour fair"},
    )
    assert captioned.status_code == 200, captioned.text
    collection = (await alice.post(f"orgs/{alpha}/collections", json={"name": "Fair"})).json()
    await alice.put(f"orgs/{alpha}/collections/{collection['id']}/assets/{fair['id']}")

    refused = await eddie.post(f"orgs/{alpha}/exports")
    assert (refused.status_code, refused.json()["code"]) == (403, "forbidden")
    started = await alice.post(f"orgs/{alpha}/exports")
    assert (started.status_code, started.json()["status"]) == (202, "pending")
    again = await alice.post(f"orgs/{alpha}/exports")
    assert again.json()["id"] == started.json()["id"]
    not_ready = await alice.get(f"orgs/{alpha}/exports/{started.json()['id']}/download")
    assert (not_ready.status_code, not_ready.json()["code"]) == (409, "export_not_ready")
    await run_jobs(storage_app)

    (export,) = (await alice.get(f"orgs/{alpha}/exports")).json()
    assert (export["status"], export["file_count"], export["asset_count"]) == ("ready", 1, 2)
    lifetime = datetime.fromisoformat(export["expires_at"]) - datetime.fromisoformat(
        export["finished_at"]
    )
    assert lifetime == timedelta(days=7)
    path = f"orgs/{alpha}/exports/{export['id']}/download"
    assert (await eddie.get(path)).status_code == 403
    download = await alice.get(path)
    assert download.status_code == 200, download.text
    assert download.headers["content-type"] == "application/zip"
    assert "framevory-alpha-" in download.headers["content-disposition"]
    assert int(download.headers["content-length"]) == export["size"] == len(download.content)
    archive = zipfile.ZipFile(io.BytesIO(download.content))
    assert archive.testzip() is None
    original = f"originals/{fair['id']}/fair.jpg"
    assert archive.namelist() == [original, DOCUMENT_NAME]
    assert archive.read(original) == PHOTO
    document = json.loads(archive.read(DOCUMENT_NAME))
    assert (document["format"], document["version"]) == ("framevory-export", 1)
    assert document["organization"]["slug"] == "alpha"
    assert {item["kind"] for item in document["sources"]} == {"managed", "local"}
    listed = {item["name"]: item for item in document["assets"]}
    assert (listed["fair.jpg"]["file"], listed["fair.jpg"]["path"]) == (original, None)
    assert listed["fair.jpg"]["caption"] == "Harbour fair"
    assert (listed["shelf.jpg"]["file"], listed["shelf.jpg"]["path"]) == (None, "shelf.jpg")
    assert document["collections"] == [
        {
            "id": collection["id"],
            "name": "Fair",
            "description": "",
            "color": "blue",
            "restricted": False,
            "asset_ids": [fair["id"]],
        }
    ]
    assert (document["events"], document["people"]) == ([], [])

    head = await alice.get(path, headers={"Range": "bytes=0-3"})
    assert (head.status_code, head.content) == (206, b"PK\x03\x04")
    actions = [event["action"] for event in await _actions(alice, alpha)]
    assert {"organization.export.start", "organization.export.download"} <= set(actions)


async def test_missing_originals_are_listed_without_a_file(
    storage_app: FastAPI, storage_client: ClientFactory, make_user: MakeUser
) -> None:
    """An upload whose stored file is gone stays in the document but has no file."""
    alice, alpha = await _alpha(storage_client, make_user)
    await upload_file(alice, alpha, "gone.jpg", PHOTO)
    await run_jobs(storage_app)
    (asset,) = (await alice.get(f"orgs/{alpha}/assets")).json()["items"]
    services = _services(storage_app)
    keys = [
        key
        async for key, _, _, _ in services.managed.bucket.iter_keys(
            services.managed.tenant_prefix(UUID(alpha)) + "uploads/"
        )
    ]
    for key in keys:
        await services.managed.bucket.delete(key)
    export = await _ready_export(storage_app, alice, alpha)
    assert (export["file_count"], export["asset_count"]) == (0, 1)
    download = await alice.get(f"orgs/{alpha}/exports/{export['id']}/download")
    archive = zipfile.ZipFile(io.BytesIO(download.content))
    assert archive.namelist() == [DOCUMENT_NAME]
    (listed,) = json.loads(archive.read(DOCUMENT_NAME))["assets"]
    assert (listed["id"], listed["file"]) == (asset["id"], None)


async def test_exports_expire_and_stay_in_their_organization(
    storage_app: FastAPI, storage_client: ClientFactory, make_user: MakeUser
) -> None:
    """Another organization cannot reach an export, and the archive is deleted after expiry."""
    alice, alpha = await _alpha(storage_client, make_user)
    beta = await create_org(alice, "beta")
    await upload_file(alice, alpha, "fair.jpg", PHOTO)
    export = await _ready_export(storage_app, alice, alpha)
    crossed = await alice.get(f"orgs/{beta}/exports/{export['id']}/download")
    assert (crossed.status_code, crossed.json()["code"]) == (404, "not_found")
    assert (await alice.get(f"orgs/{beta}/exports")).json() == []

    services = _services(storage_app)
    async with services.session_factory() as db, db.begin():
        await set_worker_context(db, UUID(alpha))
        key = (await db.get(OrganizationExport, UUID(export["id"]))).key  # type: ignore[union-attr]
        await db.execute(
            update(OrganizationExport)
            .where(OrganizationExport.id == UUID(export["id"]))
            .values(expires_at=utcnow() - timedelta(minutes=1))
        )
        await set_worker_context(db)
        await services.jobs.enqueue(db, maintenance_job(EXPIRE_KIND))
    assert key is not None
    await run_jobs(storage_app)
    (expired,) = (await alice.get(f"orgs/{alpha}/exports")).json()
    assert expired["status"] == "expired"
    with pytest.raises(ObjectNotFoundError):
        await services.managed.bucket.head(key)
    gone = await alice.get(f"orgs/{alpha}/exports/{export['id']}/download")
    assert (gone.status_code, gone.json()["code"]) == (409, "export_not_ready")


async def test_control_planes_export_suspended_organizations(
    storage_app: FastAPI, storage_client: ClientFactory, make_user: MakeUser
) -> None:
    """A provisioning token starts an export of a suspended organization and reads its state."""
    alice, alpha = await _alpha(storage_client, make_user)
    await upload_file(alice, alpha, "fair.jpg", PHOTO)
    await run_jobs(storage_app)
    services = _services(storage_app)
    async with services.session_factory() as db, db.begin():
        issued = await services.service_tokens.create(db, "billing", [TokenScope.PROVISIONING])
    control = storage_client()
    control.headers["Authorization"] = f"Bearer {issued.secret}"
    assert (await control.post("provisioning/organizations/alpha/suspend")).status_code == 200
    started = await control.post("provisioning/organizations/alpha/exports")
    assert (started.status_code, started.json()["status"]) == (202, "pending")
    missing = await control.post("provisioning/organizations/nobody/exports")
    assert missing.status_code == 404
    await run_jobs(storage_app)
    state = await control.get(f"provisioning/organizations/alpha/exports/{started.json()['id']}")
    assert (state.json()["status"], state.json()["file_count"]) == ("ready", 1)
    download = await alice.get(f"orgs/{alpha}/exports/{started.json()['id']}/download")
    assert download.status_code == 200
    (start,) = [
        event
        for event in await _actions(alice, alpha)
        if event["action"] == "organization.export.start"
    ]
    assert (start["actor_user_id"], start["details"]) == (None, {"token": "billing"})
