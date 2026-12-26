import logging

import pytest
from fastapi import FastAPI

from integration.support import (
    DEFAULT_PASSWORD,
    ClientFactory,
    MakeUser,
    create_org,
    run_jobs,
    sign_in,
)

WRONG_PASSWORD = "wrong password 7731"
S3_SECRET = "s3-secret-never-logged-0042"
SHARE_PASSWORD = "share password never logged"
NEW_PASSWORD = "invited password never logged"
CLIENT_SECRET = "client-secret-never-logged-0042"


async def test_secrets_never_reach_the_logs(
    storage_app: FastAPI,
    storage_client: ClientFactory,
    make_user: MakeUser,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Passwords, keys, share passwords and invitation tokens stay out of every log record."""
    caplog.set_level(logging.DEBUG)
    await make_user("alice@example.com", admin=True)
    alice, intruder, dora = storage_client(), storage_client(), storage_client()
    assert (await sign_in(intruder, "alice@example.com", WRONG_PASSWORD)).status_code == 401
    await sign_in(alice, "alice@example.com")
    alpha = await create_org(alice, "alpha")
    entered = await alice.put(
        "admin/connectors/google_drive",
        json={"client_id": "client", "client_secret": CLIENT_SECRET},
    )
    assert entered.status_code == 200, entered.text
    await alice.post(
        f"orgs/{alpha}/sources",
        json={
            "kind": "s3",
            "name": "Bucket",
            "endpoint": "http://rustfs:9000",
            "bucket": "missing-bucket",
            "access_key": "framevory-test-access",
            "secret_key": S3_SECRET,
        },
    )
    await run_jobs(storage_app)
    collection = (await alice.post(f"orgs/{alpha}/collections", json={"name": "Fair"})).json()
    share = await alice.post(
        f"orgs/{alpha}/shares",
        json={
            "target_type": "collection",
            "target_id": collection["id"],
            "expires_in_days": 7,
            "password": SHARE_PASSWORD,
        },
    )
    token = share.json()["url"].split("#")[1]
    opened = await dora.post("public/shares/session", json={"token": token, "password": "nope"})
    assert opened.status_code in {401, 403}
    invited = await alice.post(
        f"orgs/{alpha}/invitations", json={"email": "dora@example.com", "role": "viewer"}
    )
    invite_token = invited.json()["accept_url"].split("#token=")[1]
    accepted = await dora.post(
        "invitations/accept",
        json={"token": invite_token, "display_name": "Dora", "password": NEW_PASSWORD},
    )
    assert accepted.status_code == 200, accepted.text
    for secret in (
        DEFAULT_PASSWORD,
        WRONG_PASSWORD,
        S3_SECRET,
        SHARE_PASSWORD,
        NEW_PASSWORD,
        CLIENT_SECRET,
    ):
        assert secret not in caplog.text
    for secret in (token, invite_token):
        assert secret not in caplog.text
    assert caplog.records, "The flows should log something, so that the check means something"
