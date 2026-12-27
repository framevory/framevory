import asyncio
import hashlib
import os
from datetime import timedelta
from typing import cast
from uuid import UUID

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import func, update

from framevory.db.context import set_request_context, set_worker_context
from framevory.jobs.handlers import maintenance_job
from framevory.storage.ports import ObjectNotFoundError
from framevory.uploads.models import Upload
from framevory_api.services import Services
from integration.support import (
    ClientFactory,
    MakeUser,
    create_org,
    invite_and_join,
    run_jobs,
    send_part,
    sign_in,
    start_upload,
    upload_file,
)

MIB = 1024 * 1024
PARALLEL_UPLOADS = 4
JPEG = b"\xff\xd8\xff\xe0\x00\x10JFIF\x00"


def photo(size: int = 8 * MIB + 1000) -> bytes:
    """Return JPEG-looking bytes of the given size."""
    return JPEG + os.urandom(size - len(JPEG))


async def _alpha(
    clients: ClientFactory, make_user: MakeUser, *roles: str
) -> tuple[AsyncClient, str, list[AsyncClient]]:
    """Return the alpha admin, the organization id and members with the given roles."""
    await make_user("alice@example.com", admin=True)
    alice = clients()
    await sign_in(alice, "alice@example.com")
    alpha = await create_org(alice, "alpha")
    members = []
    for index, role in enumerate(roles):
        email = f"member{index}@example.com"
        await make_user(email)
        member = clients()
        await sign_in(member, email)
        await invite_and_join(alice, member, alpha, email, role)
        members.append(member)
    return alice, alpha, members


def _services(app: FastAPI) -> Services:
    """Return the services of a running test application."""
    return cast("Services", app.state.services)


def _stored_key(org_id: str, upload_id: str) -> str:
    """Return the key of an upload in the managed bucket."""
    return f"tenants/{org_id}/uploads/{upload_id}"


async def test_upload_is_verified_then_downloadable(
    storage_app: FastAPI, storage_client: ClientFactory, make_user: MakeUser
) -> None:
    """A two-part upload becomes an asset with the declared checksum and serves ranges."""
    alice, alpha, _ = await _alpha(storage_client, make_user)
    data = photo()
    upload = await upload_file(alice, alpha, "Holiday.jpg", data)
    assert upload["status"] == "verifying"
    assert upload["part_count"] == 2
    assert await run_jobs(storage_app) == 2
    done = (await alice.get(f"orgs/{alpha}/uploads/{upload['id']}")).json()
    assert done["status"] == "completed"
    asset = (await alice.get(f"orgs/{alpha}/assets/{done['asset_id']}")).json()
    assert asset["sha256"] == hashlib.sha256(data).hexdigest()
    assert (asset["media_type"], asset["status"], asset["error_code"], asset["size"]) == (
        "image/jpeg",
        "failed",
        "media_corrupt",
        len(data),
    )
    download = await alice.get(f"orgs/{alpha}/assets/{asset['id']}/download")
    assert download.status_code == 200
    assert download.content == data
    assert download.headers["x-content-type-options"] == "nosniff"
    assert "attachment" in download.headers["content-disposition"]
    partial = await alice.get(
        f"orgs/{alpha}/assets/{asset['id']}/download", headers={"Range": "bytes=100-199"}
    )
    assert partial.status_code == 206
    assert partial.content == data[100:200]
    assert partial.headers["content-range"] == f"bytes 100-199/{len(data)}"


async def test_interrupted_upload_resumes(
    storage_app: FastAPI, storage_client: ClientFactory, make_user: MakeUser
) -> None:
    """After an interruption the client learns which parts arrived and sends only the rest."""
    alice, alpha, _ = await _alpha(storage_client, make_user)
    data = photo()
    upload = await start_upload(alice, alpha, "clip.jpg", data, key="resume-key-1")
    assert (await send_part(alice, alpha, upload, 2, data)).status_code == 200
    early = await alice.post(f"orgs/{alpha}/uploads/{upload['id']}/complete")
    assert early.status_code == 409
    assert early.json()["code"] == "parts_missing"
    again = await start_upload(alice, alpha, "clip.jpg", data, key="resume-key-1")
    assert again["id"] == upload["id"]
    assert again["received_parts"] == [2]
    assert (await send_part(alice, alpha, again, 1, data)).status_code == 200
    assert (await alice.post(f"orgs/{alpha}/uploads/{upload['id']}/complete")).status_code == 202
    await run_jobs(storage_app)
    state = (await alice.get(f"orgs/{alpha}/uploads/{upload['id']}")).json()
    assert state["status"] == "completed"
    assert state["received_parts"] == [1, 2]


async def test_parallel_first_uploads_share_one_upload_source(
    storage_app: FastAPI, storage_client: ClientFactory, make_user: MakeUser
) -> None:
    """The first uploads of a new organization may arrive together; all of them succeed."""
    alice, alpha, _ = await _alpha(storage_client, make_user)
    files = [photo(1000 + index) for index in range(PARALLEL_UPLOADS)]
    uploads = await asyncio.gather(
        *(
            start_upload(alice, alpha, f"photo-{index}.jpg", data, key=f"parallel-key-{index}")
            for index, data in enumerate(files)
        )
    )
    assert len({upload["id"] for upload in uploads}) == PARALLEL_UPLOADS
    sources = (await alice.get(f"orgs/{alpha}/sources")).json()
    assert [source["kind"] for source in sources] == ["managed"]


async def test_upload_source_takes_a_free_name(
    storage_app: FastAPI, storage_client: ClientFactory, make_user: MakeUser
) -> None:
    """A folder source called Uploads does not block the first upload."""
    alice, alpha, _ = await _alpha(storage_client, make_user)
    folder = {"kind": "local", "name": "Uploads", "root_id": "media"}
    assert (await alice.post(f"orgs/{alpha}/sources", json=folder)).status_code == 201
    await start_upload(alice, alpha, "photo.jpg", photo(1000))
    sources = (await alice.get(f"orgs/{alpha}/sources")).json()
    assert {source["name"]: source["kind"] for source in sources} == {
        "Uploads": "local",
        "Uploads 2": "managed",
    }


async def test_checksums_are_enforced(
    storage_app: FastAPI, storage_client: ClientFactory, make_user: MakeUser
) -> None:
    """Corrupt parts are refused and a file that differs from its declaration is discarded."""
    alice, alpha, _ = await _alpha(storage_client, make_user)
    data = photo(1000)
    upload = await start_upload(alice, alpha, "a.jpg", data)
    base = f"orgs/{alpha}/uploads/{upload['id']}/parts/1"
    wrong_digest = await alice.put(
        base, content=data, headers={"Content-Digest": "sha-256=:" + "A" * 43 + "=:"}
    )
    assert wrong_digest.json()["code"] == "checksum_mismatch"
    missing_digest = await alice.put(base, content=data)
    assert missing_digest.json()["code"] == "digest_required"
    short = await send_part(alice, alpha, {**upload, "part_size": 10}, 1, data)
    assert short.json()["code"] == "part_size_mismatch"

    other = photo(1000)
    declared_wrong = await upload_file(
        alice, alpha, "b.jpg", other, key="wrong-sha-key", sha256=hashlib.sha256(b"x").hexdigest()
    )
    await run_jobs(storage_app)
    failed = (await alice.get(f"orgs/{alpha}/uploads/{declared_wrong['id']}")).json()
    assert (failed["status"], failed["error_code"], failed["asset_id"]) == (
        "failed",
        "checksum_mismatch",
        None,
    )
    services = _services(storage_app)
    with pytest.raises(ObjectNotFoundError):
        await services.managed.bucket.head(_stored_key(alpha, declared_wrong["id"]))


async def test_only_media_content_is_accepted(
    storage_app: FastAPI, storage_client: ClientFactory, make_user: MakeUser
) -> None:
    """A file named like an image that is not one fails verification; other types are refused."""
    alice, alpha, _ = await _alpha(storage_client, make_user)
    script = b"#!/bin/sh\necho hi\n" * 10
    upload = await upload_file(alice, alpha, "photo.jpg", script)
    await run_jobs(storage_app)
    state = (await alice.get(f"orgs/{alpha}/uploads/{upload['id']}")).json()
    assert (state["status"], state["error_code"]) == ("failed", "unsupported_media_type")
    refused = await alice.post(
        f"orgs/{alpha}/uploads",
        json={
            "name": "notes.txt",
            "size": 10,
            "media_type": "text/plain",
            "sha256": "0" * 64,
            "idempotency_key": "text-key-01",
        },
    )
    assert refused.json()["code"] == "unsupported_media_type"


async def test_upload_permissions_and_isolation(
    storage_app: FastAPI, storage_client: ClientFactory, make_user: MakeUser
) -> None:
    """Viewers cannot upload, uploads are private to their author and other tenants see nothing."""
    alice, alpha, (viewer, editor) = await _alpha(storage_client, make_user, "viewer", "editor")
    data = photo(2000)
    refused = await viewer.post(
        f"orgs/{alpha}/uploads",
        json={
            "name": "a.jpg",
            "size": 2000,
            "media_type": "image/jpeg",
            "sha256": hashlib.sha256(data).hexdigest(),
            "idempotency_key": "viewer-key-1",
        },
    )
    assert refused.status_code == 403
    upload = await upload_file(editor, alpha, "mine.jpg", data, key="editor-key-1")
    assert (await viewer.get(f"orgs/{alpha}/uploads/{upload['id']}")).status_code == 404
    assert (await alice.get(f"orgs/{alpha}/uploads/{upload['id']}")).status_code == 200
    conflict = await start_upload(editor, alpha, "mine.jpg", data, key="editor-key-1")
    assert conflict["id"] == upload["id"]
    clash = await editor.post(
        f"orgs/{alpha}/uploads",
        json={
            "name": "other.jpg",
            "size": 2000,
            "media_type": "image/jpeg",
            "sha256": hashlib.sha256(data).hexdigest(),
            "idempotency_key": "editor-key-1",
        },
    )
    assert clash.json()["code"] == "idempotency_conflict"
    await run_jobs(storage_app)
    asset_id = (await editor.get(f"orgs/{alpha}/uploads/{upload['id']}")).json()["asset_id"]

    await make_user("bob@example.com", admin=True)
    bob = storage_client()
    await sign_in(bob, "bob@example.com")
    beta = await create_org(bob, "beta")
    assert (await bob.get(f"orgs/{alpha}/uploads/{upload['id']}")).status_code == 404
    assert (await bob.get(f"orgs/{alpha}/assets/{asset_id}")).status_code == 404
    assert (await bob.get(f"orgs/{beta}/assets/{asset_id}")).status_code == 404
    assert (await bob.get(f"orgs/{beta}/assets/{asset_id}/download")).status_code == 404
    assert (await bob.get(f"orgs/{beta}/assets")).json()["items"] == []


async def test_history_lists_own_uploads(
    storage_app: FastAPI, storage_client: ClientFactory, make_user: MakeUser
) -> None:
    """Members page through their own uploads; the asset is given while they can open it."""
    alice, alpha, (viewer, editor) = await _alpha(storage_client, make_user, "viewer", "editor")
    url = f"orgs/{alpha}/uploads"
    first = await upload_file(editor, alpha, "first.jpg", photo(2000), key="history-key-1")
    await run_jobs(storage_app)
    second = await start_upload(editor, alpha, "second.jpg", photo(3000), key="history-key-2")
    other = await start_upload(alice, alpha, "other.jpg", photo(3000), key="history-key-3")

    newest = (await editor.get(url, params={"limit": 1})).json()
    assert [(item["id"], item["status"]) for item in newest["items"]] == [(second["id"], "open")]
    assert newest["next_cursor"] == second["id"]
    oldest = (await editor.get(url, params={"cursor": newest["next_cursor"]})).json()
    assert oldest["next_cursor"] is None
    (record,) = oldest["items"]
    assert (record["id"], record["name"], record["size"]) == (first["id"], "first.jpg", 2000)
    assert (record["status"], record["error_code"]) == ("completed", None)
    assert (await editor.get(f"orgs/{alpha}/assets/{record['asset_id']}")).status_code == 200

    assert [item["id"] for item in (await alice.get(url)).json()["items"]] == [other["id"]]
    assert (await viewer.get(url)).json() == {"items": [], "next_cursor": None}

    assert (await alice.delete(f"orgs/{alpha}/assets/{record['asset_id']}")).status_code == 204
    trashed = (await editor.get(url)).json()["items"][1]
    assert (trashed["status"], trashed["asset_id"]) == ("completed", None)


async def test_abort_trash_purge_and_expiry(
    storage_app: FastAPI, storage_client: ClientFactory, make_user: MakeUser
) -> None:
    """Aborted uploads close, trashed assets are purged and expired uploads are aborted."""
    alice, alpha, (editor,) = await _alpha(storage_client, make_user, "editor")
    services = _services(storage_app)
    data = photo(3000)
    aborted = await start_upload(alice, alpha, "x.jpg", data, key="abort-key-1")
    assert (await alice.delete(f"orgs/{alpha}/uploads/{aborted['id']}")).status_code == 204
    closed = await send_part(alice, alpha, aborted, 1, data)
    assert closed.json()["code"] == "upload_closed"

    upload = await upload_file(alice, alpha, "keep.jpg", data, key="trash-key-1")
    await run_jobs(storage_app)
    asset_id = (await alice.get(f"orgs/{alpha}/uploads/{upload['id']}")).json()["asset_id"]
    forbidden = await editor.delete(f"orgs/{alpha}/assets/{asset_id}")
    assert forbidden.status_code == 403
    assert (await alice.delete(f"orgs/{alpha}/assets/{asset_id}")).status_code == 204
    assert (await alice.get(f"orgs/{alpha}/assets/{asset_id}")).status_code == 404

    stale = await start_upload(alice, alpha, "late.jpg", data, key="expiry-key-1")
    async with services.session_factory() as db, db.begin():
        await set_request_context(db, tenant_id=UUID(alpha))
        await db.execute(
            update(Upload)
            .where(Upload.id == UUID(stale["id"]))
            .values(expires_at=func.now() - timedelta(days=2))
        )
    async with services.session_factory() as db, db.begin():
        await set_worker_context(db)
        await services.jobs.enqueue(db, maintenance_job("assets.purge"))
        await services.jobs.enqueue(db, maintenance_job("uploads.cleanup"))
    await run_jobs(storage_app)
    with pytest.raises(ObjectNotFoundError):
        await services.managed.bucket.head(_stored_key(alpha, upload["id"]))
    expired = (await alice.get(f"orgs/{alpha}/uploads/{stale['id']}")).json()
    assert (expired["status"], expired["error_code"]) == ("aborted", "expired")
