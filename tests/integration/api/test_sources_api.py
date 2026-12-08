import dataclasses
import os
from pathlib import Path
from typing import Any

from fastapi import FastAPI
from httpx import AsyncClient

from framevory.config.schema import FramevoryConfig
from framevory.config.secrets import SecretResolver
from framevory.storage.managed import managed_location
from framevory.storage.s3 import open_bucket
from integration.support import (
    ClientFactory,
    MakeUser,
    create_org,
    invite_and_join,
    run_jobs,
    sign_in,
)
from media_files import jpeg

JPEG = b"\xff\xd8\xff\xe0" + b"j" * 200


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


async def _names(client: AsyncClient, org_id: str, source_id: str) -> dict[str, str]:
    """Return asset names with their status for one source."""
    page = (await client.get(f"orgs/{org_id}/assets", params={"source_id": source_id})).json()
    return {item["name"]: item["status"] for item in page["items"]}


def _local(name: str, **extra: Any) -> dict[str, Any]:
    """Return the body that creates a local source in the media root."""
    return {"kind": "local", "name": name, "root_id": "media", **extra}


async def test_local_folder_is_scanned_and_served(
    storage_app: FastAPI, storage_client: ClientFactory, make_user: MakeUser, media_root: Path
) -> None:
    """Media files are registered, changes are detected and links out of the root are ignored."""
    (media_root / "trip").mkdir()
    (media_root / "trip" / "beach.jpg").write_bytes(JPEG)
    (media_root / "clip.mp4").write_bytes(b"\x00\x00\x00\x18ftypisom" + b"v" * 100)
    (media_root / "notes.txt").write_text("not media")
    outside = media_root.parent / "private.jpg"
    outside.write_bytes(b"secret")
    (media_root / "escape.jpg").symlink_to(outside)
    alice, alpha, _ = await _alpha(storage_client, make_user)
    roots = (await alice.get(f"orgs/{alpha}/local-roots")).json()
    assert roots == [{"id": "media", "display_name": "Media"}]
    source = (await alice.post(f"orgs/{alpha}/sources", json=_local("Archive"))).json()
    assert await run_jobs(storage_app) == 2
    assert await _names(alice, alpha, source["id"]) == {
        "beach.jpg": "failed",
        "clip.mp4": "pending",
    }
    assets = (await alice.get(f"orgs/{alpha}/assets")).json()["items"]
    beach = next(item for item in assets if item["name"] == "beach.jpg")
    download = await alice.get(f"orgs/{alpha}/assets/{beach['id']}/download")
    assert download.content == JPEG

    (media_root / "trip" / "beach.jpg").unlink()
    (media_root / "new.png").write_bytes(b"\x89PNG\r\n\x1a\n")
    assert (await alice.post(f"orgs/{alpha}/sources/{source['id']}/sync")).status_code == 202
    await run_jobs(storage_app)
    assert await _names(alice, alpha, source["id"]) == {
        "beach.jpg": "missing",
        "clip.mp4": "pending",
        "new.png": "failed",
    }
    jobs = (await alice.get(f"orgs/{alpha}/jobs")).json()["items"]
    assert [(job["kind"], job["state"]) for job in jobs] == [
        ("asset.index", "failed"),
        ("asset.index", "failed"),
        ("source.sync", "succeeded"),
    ]
    assert (await alice.post(f"orgs/{alpha}/sources/{source['id']}/test")).status_code == 204


async def test_local_paths_stay_inside_allowed_roots(
    storage_client: ClientFactory, make_user: MakeUser, media_root: Path
) -> None:
    """Parent references, unknown roots and organizations without the root are refused."""
    (media_root / "inside").mkdir()
    alice, alpha, _ = await _alpha(storage_client, make_user)
    escape = await alice.post(f"orgs/{alpha}/sources", json=_local("A", subpath="../"))
    assert (escape.status_code, escape.json()["code"]) == (422, "path_escape")
    absolute = await alice.post(f"orgs/{alpha}/sources", json=_local("B", subpath="/etc"))
    assert absolute.json()["code"] == "path_escape"
    unknown = await alice.post(f"orgs/{alpha}/sources", json={**_local("C"), "root_id": "nope"})
    assert unknown.json()["code"] == "local_root_not_found"
    inside = await alice.post(f"orgs/{alpha}/sources", json=_local("D", subpath="inside"))
    assert inside.status_code == 201
    assert inside.json()["settings"] == {"root_id": "media", "subpath": "inside"}

    beta = await create_org(alice, "beta")
    assert (await alice.get(f"orgs/{beta}/local-roots")).json() == []
    refused = await alice.post(f"orgs/{beta}/sources", json=_local("E"))
    assert refused.json()["code"] == "local_root_not_found"


async def test_restricted_source_is_visible_to_its_groups_only(
    storage_app: FastAPI, storage_client: ClientFactory, make_user: MakeUser, media_root: Path
) -> None:
    """Members outside the granted groups see neither the source nor its assets."""
    (media_root / "board.jpg").write_bytes(JPEG)
    alice, alpha, (insider, outsider) = await _alpha(storage_client, make_user, "viewer", "viewer")
    group = (await alice.post(f"orgs/{alpha}/groups", json={"name": "Board"})).json()
    insider_id = (await insider.get("me")).json()["id"]
    await alice.put(f"orgs/{alpha}/groups/{group['id']}/members/{insider_id}")
    source = (
        await alice.post(
            f"orgs/{alpha}/sources",
            json=_local("Board", access="restricted", group_ids=[group["id"]]),
        )
    ).json()
    assert source["group_ids"] == [group["id"]]
    await run_jobs(storage_app)
    asset = (await alice.get(f"orgs/{alpha}/assets")).json()["items"][0]
    assert [item["name"] for item in (await insider.get(f"orgs/{alpha}/sources")).json()] == [
        "Board"
    ]
    assert (await insider.get(f"orgs/{alpha}/assets/{asset['id']}/download")).status_code == 200
    assert (await outsider.get(f"orgs/{alpha}/sources")).json() == []
    assert (await outsider.get(f"orgs/{alpha}/assets")).json()["items"] == []
    assert (await outsider.get(f"orgs/{alpha}/assets/{asset['id']}")).status_code == 404
    assert (await outsider.get(f"orgs/{alpha}/assets/{asset['id']}/download")).status_code == 404
    assert (await insider.get(f"orgs/{alpha}/sources")).json()[0]["settings"] == {}

    opened = await alice.patch(
        f"orgs/{alpha}/sources/{source['id']}", json={"access": "organization"}
    )
    assert opened.json()["group_ids"] == []
    assert (await outsider.get(f"orgs/{alpha}/assets/{asset['id']}")).status_code == 200
    assert (await outsider.post(f"orgs/{alpha}/sources/{source['id']}/sync")).status_code == 403


async def test_private_s3_endpoint_needs_instance_approval(
    new_client: ClientFactory, make_user: MakeUser
) -> None:
    """With the default policy an endpoint on a private network is refused."""
    alice, alpha, _ = await _alpha(new_client, make_user)
    response = await alice.post(
        f"orgs/{alpha}/sources",
        json={
            "kind": "s3",
            "name": "Bucket",
            "endpoint": "http://rustfs:9000",
            "bucket": "external-media",
            "access_key": "key",
            "secret_key": "secret",
        },
    )
    assert (response.status_code, response.json()["code"]) == (422, "endpoint_not_allowed")


async def test_external_bucket_is_read_without_exposing_keys(
    storage_app: FastAPI,
    storage_client: ClientFactory,
    make_user: MakeUser,
    config: FramevoryConfig,
    secrets: SecretResolver,
) -> None:
    """Objects under the prefix are registered and served; the keys never leave the server."""
    location = managed_location(config.storage.managed, secrets)
    bucket_name = f"external-{os.urandom(4).hex()}"
    photo = jpeg()
    async with open_bucket(dataclasses.replace(location, bucket=bucket_name)) as bucket:
        await bucket.ensure_exists()
        await bucket.put("photos/x.jpg", photo, "image/jpeg")
        await bucket.put("photos/readme.txt", b"text", "text/plain")
        await bucket.put("other/y.jpg", JPEG, "image/jpeg")
    alice, alpha, _ = await _alpha(storage_client, make_user)
    created = await alice.post(
        f"orgs/{alpha}/sources",
        json={
            "kind": "s3",
            "name": "Bucket",
            "endpoint": "http://rustfs:9000",
            "bucket": bucket_name,
            "prefix": "photos",
            "access_key": location.access_key,
            "secret_key": location.secret_key,
        },
    )
    assert created.status_code == 201, created.text
    assert location.secret_key not in created.text
    assert created.json()["settings"]["prefix"] == "photos/"
    await run_jobs(storage_app)
    assert await _names(alice, alpha, created.json()["id"]) == {"x.jpg": "ready"}
    asset = (await alice.get(f"orgs/{alpha}/assets")).json()["items"][0]
    assert asset["thumbnail_url"] is not None
    assert (await alice.get(f"orgs/{alpha}/assets/{asset['id']}/download")).content == photo
    rotated = await alice.patch(
        f"orgs/{alpha}/sources/{created.json()['id']}",
        json={"access_key": location.access_key, "secret_key": "wrong-secret"},
    )
    assert rotated.status_code == 200
    failed = await alice.post(f"orgs/{alpha}/sources/{created.json()['id']}/test")
    assert (failed.status_code, failed.json()["code"]) == (503, "storage_unavailable")


async def test_sources_do_not_leak_between_tenants(
    storage_app: FastAPI, storage_client: ClientFactory, make_user: MakeUser, media_root: Path
) -> None:
    """Another organization's admin cannot read, change or scan a source."""
    (media_root / "a.jpg").write_bytes(JPEG)
    alice, alpha, _ = await _alpha(storage_client, make_user)
    source = (await alice.post(f"orgs/{alpha}/sources", json=_local("Archive"))).json()
    await run_jobs(storage_app)
    await make_user("bob@example.com")
    bob = storage_client()
    await sign_in(bob, "bob@example.com")
    beta = await create_org(alice, "beta")
    await invite_and_join(alice, bob, beta, "bob@example.com", "admin")
    for path in (f"orgs/{beta}/sources/{source['id']}", f"orgs/{alpha}/sources/{source['id']}"):
        assert (await bob.get(path)).status_code == 404
        assert (await bob.patch(path, json={"name": "Mine"})).status_code == 404
        assert (await bob.post(f"{path}/sync")).status_code == 404
        assert (await bob.delete(path)).status_code == 404
    assert (await bob.get(f"orgs/{beta}/sources")).json() == []
    managed = await alice.get(f"orgs/{alpha}/sources")
    assert [item["kind"] for item in managed.json()] == ["local"]
