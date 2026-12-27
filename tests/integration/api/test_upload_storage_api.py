import dataclasses
import os
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Any, cast
from uuid import UUID

import pytest_asyncio
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import func, select, update

from framevory.assets.models import Asset
from framevory.config.schema import FramevoryConfig
from framevory.config.secrets import SecretResolver
from framevory.db.context import set_worker_context
from framevory.jobs.handlers import maintenance_job
from framevory.jobs.models import Job
from framevory.provisioning.models import TokenScope
from framevory.storage.managed import managed_location
from framevory.storage.s3 import S3Bucket, open_bucket
from framevory_api.services import Services
from integration.support import (
    ClientFactory,
    MakeUser,
    create_org,
    invite_and_join,
    run_jobs,
    sign_in,
    start_upload,
    upload_file,
)
from media_files import jpeg, picture

PART = 8 * 1024 * 1024
PHOTO = jpeg()
OTHER_PHOTO = jpeg(picture(320, 200))
LARGE = PHOTO + os.urandom(PART)
OWN_FILE = "2025/wedding.jpg"


@dataclass
class ExternalBucket:
    """A bucket of the organization with the request body that selects it."""

    bucket: S3Bucket
    body: dict[str, Any]

    async def keys(self, prefix: str = "") -> set[str]:
        """Return the keys below a prefix."""
        return {key async for key, _, _, _ in self.bucket.iter_keys(prefix)}


@pytest_asyncio.fixture
async def external(
    config: FramevoryConfig, secrets: SecretResolver
) -> AsyncIterator[ExternalBucket]:
    """Create a bucket that already holds a photo and a text file."""
    name = f"studio-{os.urandom(4).hex()}"
    location = dataclasses.replace(managed_location(config.storage.managed, secrets), bucket=name)
    async with open_bucket(location) as bucket:
        await bucket.ensure_exists()
        await bucket.put(OWN_FILE, PHOTO, "image/jpeg")
        await bucket.put("2025/notes.txt", b"text", "text/plain")
        body = {
            "endpoint": location.endpoint,
            "region": location.region,
            "bucket": name,
            "path_style": True,
            "access_key": location.access_key,
            "secret_key": location.secret_key,
        }
        yield ExternalBucket(bucket, body)


async def _alpha(clients: ClientFactory, make_user: MakeUser) -> tuple[AsyncClient, str]:
    """Return the admin of a new alpha organization and its id."""
    await make_user("alice@example.com", admin=True)
    alice = clients()
    await sign_in(alice, "alice@example.com")
    return alice, await create_org(alice, "alpha")


async def _upload(app: FastAPI, client: AsyncClient, org_id: str, name: str, data: bytes) -> str:
    """Upload a file, run its jobs and return the asset id."""
    key = f"upload-key-{name.replace('.', '-')}"
    upload = await upload_file(client, org_id, name, data, key=key)
    await run_jobs(app)
    done = (await client.get(f"orgs/{org_id}/uploads/{upload['id']}")).json()
    assert done["status"] == "completed", done
    return cast("str", done["asset_id"])


async def _use_external(
    client: AsyncClient, org_id: str, external: ExternalBucket, **changes: Any
) -> dict[str, Any]:
    """Send new uploads to the external bucket and return the storage."""
    response = await client.put(
        f"orgs/{org_id}/upload-storage", json={"type": "external", **external.body, **changes}
    )
    assert response.status_code == 200, response.text
    return cast("dict[str, Any]", response.json())


async def _download(client: AsyncClient, org_id: str, asset_id: str) -> bytes:
    """Return the original file of an asset."""
    response = await client.get(f"orgs/{org_id}/assets/{asset_id}/download")
    assert response.status_code == 200, response.text
    return response.content


async def _managed_uploads(app: FastAPI, org_id: str) -> set[str]:
    """Return the keys of the uploads in the managed bucket."""
    services = cast("Services", app.state.services)
    prefix = f"tenants/{org_id}/uploads/"
    return {key async for key, _, _, _ in services.managed.bucket.iter_keys(prefix)}


async def _run_delayed_jobs(app: FastAPI, org_id: str) -> None:
    """Run the deletions of old copies as if their waiting time was over."""
    services = cast("Services", app.state.services)
    async with services.session_factory() as db, db.begin():
        await set_worker_context(db, UUID(org_id))
        await db.execute(
            update(Job).where(Job.kind == "upload.delete").values(run_after=func.now())
        )
    await run_jobs(app)


async def test_uploads_go_to_the_selected_bucket(
    storage_app: FastAPI,
    storage_client: ClientFactory,
    make_user: MakeUser,
    external: ExternalBucket,
) -> None:
    """New uploads are written, read and deleted in the external bucket, and nothing else is."""
    alice, alpha = await _alpha(storage_client, make_user)
    url = f"orgs/{alpha}/upload-storage"
    internal = (await alice.get(url)).json()
    assert (internal["type"], internal["bucket"], internal["moving"]) == ("internal", None, False)

    report = await alice.post(f"{url}/check", json=external.body)
    assert report.json() == {
        "movable_files": 0,
        "existing_files": 1,
        "existing_more": False,
        "already_source": False,
    }
    before = await external.keys()
    assert not await external.keys("framevory-uploads/")
    selected = await _use_external(alice, alpha, external)
    assert (selected["type"], selected["bucket"]) == ("external", external.body["bucket"])
    assert external.body["secret_key"] not in str(selected)

    asset_id = await _upload(storage_app, alice, alpha, "large.jpg", LARGE)
    assert await _download(alice, alpha, asset_id) == LARGE
    partial = await alice.get(
        f"orgs/{alpha}/assets/{asset_id}/download", headers={"Range": "bytes=5-9"}
    )
    assert (partial.status_code, partial.content) == (206, LARGE[5:10])
    (key,) = await external.keys("framevory-uploads/")
    assert key.startswith(f"framevory-uploads/{alpha}/")
    assert await _managed_uploads(storage_app, alpha) == set()

    services = cast("Services", storage_app.state.services)
    assert (await alice.delete(f"orgs/{alpha}/assets/{asset_id}")).status_code == 204
    async with services.session_factory() as db, db.begin():
        await set_worker_context(db)
        await services.jobs.enqueue(db, maintenance_job("assets.purge"))
    await run_jobs(storage_app)
    assert await external.keys() == before


async def test_current_uploads_move_to_the_bucket_and_back(
    storage_app: FastAPI,
    storage_client: ClientFactory,
    make_user: MakeUser,
    external: ExternalBucket,
) -> None:
    """A move copies each file, keeps it readable and deletes the old copy later."""
    alice, alpha = await _alpha(storage_client, make_user)
    files = {"small.jpg": PHOTO, "large.jpg": LARGE + os.urandom(PART)}
    assets = {
        await _upload(storage_app, alice, alpha, name, data): data for name, data in files.items()
    }
    report = (await alice.post(f"orgs/{alpha}/upload-storage/check", json=external.body)).json()
    assert report["movable_files"] == len(files)

    kept = await _use_external(alice, alpha, external)
    assert (kept["files_elsewhere"], kept["moving"]) == (len(files), False)
    started = await _use_external(alice, alpha, external, move_uploads=True)
    assert started["moving"] is True
    await run_jobs(storage_app)
    moved = (await alice.get(f"orgs/{alpha}/upload-storage")).json()
    assert (moved["files_elsewhere"], moved["external_files"]) == (0, len(files))
    assert moved["moving"] is False
    assert len(await _managed_uploads(storage_app, alpha)) == len(files)
    for asset_id, data in assets.items():
        assert await _download(alice, alpha, asset_id) == data
    await _run_delayed_jobs(storage_app, alpha)
    assert await _managed_uploads(storage_app, alpha) == set()

    back = await alice.put(
        f"orgs/{alpha}/upload-storage", json={"type": "internal", "move_uploads": True}
    )
    assert (back.json()["type"], back.json()["files_elsewhere"]) == ("internal", len(files))
    await run_jobs(storage_app)
    await _run_delayed_jobs(storage_app, alpha)
    for asset_id, data in assets.items():
        assert await _download(alice, alpha, asset_id) == data
    assert await external.keys() == {OWN_FILE, "2025/notes.txt"}


async def test_a_lost_file_does_not_stop_the_move(
    storage_app: FastAPI,
    storage_client: ClientFactory,
    make_user: MakeUser,
    external: ExternalBucket,
) -> None:
    """The other files move, the job retries and the lost file keeps its location."""
    alice, alpha = await _alpha(storage_client, make_user)
    services = cast("Services", storage_app.state.services)
    lost = await _upload(storage_app, alice, alpha, "lost.jpg", PHOTO)
    (key,) = await _managed_uploads(storage_app, alpha)
    await services.managed.bucket.delete(key)
    kept = await _upload(storage_app, alice, alpha, "kept.jpg", OTHER_PHOTO)
    await _use_external(alice, alpha, external, move_uploads=True)
    await run_jobs(storage_app)
    storage = (await alice.get(f"orgs/{alpha}/upload-storage")).json()
    assert (storage["files_elsewhere"], storage["external_files"]) == (1, 1)
    assert await _download(alice, alpha, kept) == OTHER_PHOTO
    async with services.session_factory() as db, db.begin():
        await set_worker_context(db, UUID(alpha))
        job = await db.scalar(select(Job).where(Job.kind == "uploads.move"))
        location = await db.scalar(select(Asset.external_id).where(Asset.id == UUID(lost)))
    assert job is not None
    assert (job.state, job.error_code) == ("retry_wait", "uploads_not_moved")
    assert location == key.removeprefix(f"tenants/{alpha}/")


async def test_photos_of_the_bucket_become_a_source(
    storage_app: FastAPI,
    storage_client: ClientFactory,
    make_user: MakeUser,
    external: ExternalBucket,
) -> None:
    """The existing photos are added read-only, and stored uploads are not added again."""
    alice, alpha = await _alpha(storage_client, make_user)
    group = (await alice.post(f"orgs/{alpha}/groups", json={"name": "Editors"})).json()
    await external.bucket.put("framevory-uploads/other/photo.jpg", PHOTO, "image/jpeg")
    await _use_external(
        alice, alpha, external, add_existing={"access": "restricted", "group_ids": [group["id"]]}
    )
    await run_jobs(storage_app)
    (source,) = (await alice.get(f"orgs/{alpha}/sources")).json()
    assert (source["kind"], source["name"]) == ("s3", external.body["bucket"])
    assert (source["access"], source["group_ids"]) == ("restricted", [group["id"]])
    page = (await alice.get(f"orgs/{alpha}/assets", params={"source_id": source["id"]})).json()
    assert [(item["name"], item["status"]) for item in page["items"]] == [("wedding.jpg", "ready")]

    report = (await alice.post(f"orgs/{alpha}/upload-storage/check", json=external.body)).json()
    assert (report["existing_files"], report["already_source"]) == (1, True)
    await _use_external(alice, alpha, external, add_existing={})
    assert len((await alice.get(f"orgs/{alpha}/sources")).json()) == 1


async def test_keys_are_tested_and_belong_to_one_bucket(
    storage_app: FastAPI,
    storage_client: ClientFactory,
    make_user: MakeUser,
    external: ExternalBucket,
) -> None:
    """Wrong keys change nothing, and stored keys serve only the bucket they were given for."""
    alice, alpha = await _alpha(storage_client, make_user)
    url = f"orgs/{alpha}/upload-storage"
    without_keys = {
        name: value for name, value in external.body.items() if not name.endswith("_key")
    }
    missing = await alice.post(f"{url}/check", json=without_keys)
    assert (missing.status_code, missing.json()["code"]) == (422, "bucket_keys_required")
    half = await alice.post(f"{url}/check", json={**without_keys, "access_key": "only"})
    assert half.status_code == 422
    wrong = {"type": "external", **external.body, "secret_key": "wrong-secret"}
    for refused in (
        await alice.post(f"{url}/check", json={**external.body, "secret_key": "wrong-secret"}),
        await alice.put(url, json=wrong),
    ):
        assert (refused.status_code, refused.json()["code"]) == (422, "upload_storage_refused")
    assert (await alice.get(url)).json()["type"] == "internal"

    await _use_external(alice, alpha, external)
    assert (await alice.post(f"{url}/check", json=without_keys)).status_code == 200
    other = await alice.post(f"{url}/check", json={**without_keys, "bucket": "other-bucket"})
    assert other.json()["code"] == "bucket_keys_required"


async def test_only_admins_of_the_organization_change_the_storage(
    storage_app: FastAPI,
    storage_client: ClientFactory,
    make_user: MakeUser,
    external: ExternalBucket,
) -> None:
    """Editors are refused, and an admin of another organization sees no bucket."""
    alice, alpha = await _alpha(storage_client, make_user)
    await _use_external(alice, alpha, external)
    await make_user("eddie@example.com")
    eddie = storage_client()
    await sign_in(eddie, "eddie@example.com")
    await invite_and_join(alice, eddie, alpha, "eddie@example.com", "editor")
    beta = await create_org(alice, "beta")
    await make_user("bob@example.com")
    bob = storage_client()
    await sign_in(bob, "bob@example.com")
    await invite_and_join(alice, bob, beta, "bob@example.com", "admin")
    url = f"orgs/{alpha}/upload-storage"
    for client, status in ((eddie, 403), (bob, 404)):
        assert (await client.get(url)).status_code == status
        assert (await client.post(f"{url}/check", json=external.body)).status_code == status
        assert (await client.put(url, json={"type": "internal"})).status_code == status
    assert (await bob.get(f"orgs/{beta}/upload-storage")).json()["type"] == "internal"
    assert (await alice.get(url)).json()["type"] == "external"


async def test_private_bucket_address_needs_instance_approval(
    new_client: ClientFactory, make_user: MakeUser, external: ExternalBucket
) -> None:
    """With the default policy an endpoint on a private network is refused."""
    alice, alpha = await _alpha(new_client, make_user)
    refused = await alice.post(f"orgs/{alpha}/upload-storage/check", json=external.body)
    assert (refused.status_code, refused.json()["code"]) == (422, "endpoint_not_allowed")


async def test_deleting_the_organization_keeps_the_files_of_its_bucket(
    storage_app: FastAPI,
    storage_client: ClientFactory,
    make_user: MakeUser,
    external: ExternalBucket,
) -> None:
    """Finished uploads stay in the external bucket; the organization itself goes."""
    alice, alpha = await _alpha(storage_client, make_user)
    await _use_external(alice, alpha, external)
    await _upload(storage_app, alice, alpha, "photo.jpg", PHOTO)
    await start_upload(alice, alpha, "open.jpg", PHOTO, key="open-upload-1")
    before = await external.keys()
    services = cast("Services", storage_app.state.services)
    async with services.session_factory() as db, db.begin():
        issued = await services.service_tokens.create(db, "billing", [TokenScope.PROVISIONING])
    control = storage_client()
    control.headers["Authorization"] = f"Bearer {issued.secret}"
    path = "provisioning/organizations/alpha"
    assert (await control.post(f"{path}/suspend")).status_code == 200
    assert (await control.delete(path, params={"confirm": "alpha"})).status_code == 202
    await run_jobs(storage_app)
    assert (await control.get(path)).status_code == 404
    assert await external.keys() == before
    assert len(before) == 3
