import base64
import hashlib
from collections.abc import Awaitable, Callable
from typing import Any, cast

from fastapi import FastAPI
from httpx import AsyncClient, Response

from framevory.auth.models import User
from framevory.db.context import set_worker_context
from framevory.jobs.handlers import HandlerContext, build_handlers
from framevory.jobs.runner import JobRunner
from framevory_api.cookies import CSRF_COOKIE, CSRF_HEADER
from framevory_api.services import Services

DEFAULT_PASSWORD = "correct horse battery"

MakeUser = Callable[..., Awaitable[User]]
ClientFactory = Callable[[], AsyncClient]


async def sign_in(client: AsyncClient, email: str, password: str = DEFAULT_PASSWORD) -> Response:
    """Log in and make later requests send the CSRF header."""
    response = await client.post("auth/login", json={"email": email, "password": password})
    if response.status_code == 200:
        client.headers[CSRF_HEADER] = response.json()["csrf_token"]
    return response


def csrf_cookie(client: AsyncClient) -> str | None:
    """Return the readable CSRF cookie the browser would hold."""
    return client.cookies.get(CSRF_COOKIE)


async def create_org(client: AsyncClient, slug: str) -> str:
    """Create an organization as a signed-in instance admin and return its id."""
    response = await client.post("orgs", json={"name": slug.title(), "slug": slug})
    assert response.status_code == 201, response.text
    return str(response.json()["id"])


async def invite_and_join(
    admin: AsyncClient, member: AsyncClient, org_id: str, email: str, role: str
) -> None:
    """Invite a signed-in user and accept the invitation as that user."""
    response = await admin.post(f"orgs/{org_id}/invitations", json={"email": email, "role": role})
    assert response.status_code == 201, response.text
    token = response.json()["accept_url"].split("#token=")[1]
    accepted = await member.post("invitations/accept", json={"token": token})
    assert accepted.status_code == 200, accepted.text


def content_digest(data: bytes) -> str:
    """Return an RFC 9530 Content-Digest header value for data."""
    return "sha-256=:" + base64.b64encode(hashlib.sha256(data).digest()).decode() + ":"


async def start_upload(
    client: AsyncClient,
    org_id: str,
    name: str,
    data: bytes,
    *,
    key: str = "upload-key-0001",
    sha256: str | None = None,
) -> dict[str, Any]:
    """Declare an upload and return its description."""
    response = await client.post(
        f"orgs/{org_id}/uploads",
        json={
            "name": name,
            "size": len(data),
            "media_type": "image/jpeg",
            "sha256": sha256 or hashlib.sha256(data).hexdigest(),
            "idempotency_key": key,
        },
    )
    assert response.status_code == 201, response.text
    return cast("dict[str, Any]", response.json())


async def send_part(
    client: AsyncClient, org_id: str, upload: dict[str, Any], number: int, data: bytes
) -> Response:
    """Send one part of a file with its checksum."""
    size = upload["part_size"]
    chunk = data[(number - 1) * size : number * size]
    return await client.put(
        f"orgs/{org_id}/uploads/{upload['id']}/parts/{number}",
        content=chunk,
        headers={
            "Content-Digest": content_digest(chunk),
            "Content-Type": "application/octet-stream",
        },
    )


async def upload_file(
    client: AsyncClient, org_id: str, name: str, data: bytes, **options: Any
) -> dict[str, Any]:
    """Send a whole file and complete the upload."""
    upload = await start_upload(client, org_id, name, data, **options)
    for number in range(1, upload["part_count"] + 1):
        response = await send_part(client, org_id, upload, number, data)
        assert response.status_code == 200, response.text
    completed = await client.post(f"orgs/{org_id}/uploads/{upload['id']}/complete")
    assert completed.status_code == 202, completed.text
    return cast("dict[str, Any]", completed.json())


async def run_jobs(app: FastAPI) -> int:
    """Run every due job of the application, as the worker would, and count them."""
    services = cast("Services", app.state.services)
    handlers = build_handlers(
        HandlerContext(
            services.session_factory,
            services.config,
            services.managed,
            services.upload_stores,
            services.sources,
            services.jobs,
            services.audit,
            services.ai,
            services.connectors,
            services.quotas,
            services.http,
        )
    )
    runner = JobRunner(services.session_factory, services.jobs, handlers)
    count = 0
    while True:
        async with services.session_factory() as db, db.begin():
            await set_worker_context(db)
            due = await services.jobs.take_due(db)
        if not due:
            return count
        for job in due:
            await runner.run(job.id)
            count += 1
