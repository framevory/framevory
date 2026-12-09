import base64
from collections.abc import AsyncIterator
from typing import Any

import httpx
import pytest
import respx

from framevory.common.egress import EndpointNotAllowedError
from framevory.connectors.base import CloudFolder
from framevory.connectors.google_drive import GoogleDrive, folder_id_from_url
from framevory.connectors.http import AuthorizedApi, FolderNotFoundError, ProviderHttp
from framevory.connectors.microsoft import GraphDrive, share_token
from framevory.storage.ports import ObjectNotFoundError

HOST = "drive.example.test"
GRAPH_HOST = "graph.example.test"
DRIVE = f"https://{HOST}/drive/v3"
GRAPH = f"https://{GRAPH_HOST}/v1.0"
ROOT = CloudFolder(id="root", name="Root", drive_id="b!drive")


class Tokens:
    """A fixed access token."""

    async def access_token(self, *, renew: bool = False) -> str:
        """Return the same token every time."""
        return "token"


@pytest.fixture
async def api() -> AsyncIterator[AuthorizedApi]:
    """Return an API client for respx routes."""
    async with httpx.AsyncClient() as client:
        yield AuthorizedApi(ProviderHttp(client), client, Tokens())


@pytest.mark.parametrize(
    ("url", "folder_id"),
    [
        ("https://drive.google.com/drive/folders/1AbC_d-9?usp=sharing", "1AbC_d-9"),
        ("https://drive.google.com/drive/u/1/folders/XyZ", "XyZ"),
        ("https://drive.google.com/open?id=Q1", "Q1"),
        ("  0BxFolder  ", "0BxFolder"),
    ],
)
def test_drive_links_give_the_folder_id(url: str, folder_id: str) -> None:
    """Folder links, open links and bare ids are accepted."""
    assert folder_id_from_url(url) == folder_id


@pytest.mark.parametrize(
    "url",
    [
        "http://drive.google.com/drive/folders/abc",
        "https://evil.test/drive/folders/abc",
        "https://drive.google.com/file/d/abc/view",
        "abc/../def",
    ],
)
def test_other_links_are_refused(url: str) -> None:
    """Links that are not Drive folder links are refused."""
    with pytest.raises(FolderNotFoundError):
        folder_id_from_url(url)


@respx.mock
async def test_drive_permissions_fail_closed(api: AuthorizedApi) -> None:
    """Users and groups map; link-only domain and public access grant nothing."""
    permissions: list[dict[str, Any]] = [
        {"type": "user", "emailAddress": "Ann@Corp.test"},
        {"type": "group", "emailAddress": "Team@Corp.test"},
        {"type": "domain", "domain": "corp.test", "allowFileDiscovery": True},
        {"type": "domain", "domain": "other.test", "allowFileDiscovery": False},
        {"type": "anyone", "allowFileDiscovery": False},
        {"type": "user"},
    ]

    def first_or_second(request: httpx.Request) -> httpx.Response:
        if request.url.params.get("pageToken") == "p2":
            return httpx.Response(
                200, json={"permissions": [{"type": "anyone", "allowFileDiscovery": True}]}
            )
        return httpx.Response(200, json={"permissions": permissions, "nextPageToken": "p2"})

    respx.route(host=HOST, path="/drive/v3/files/f1/permissions").mock(side_effect=first_or_second)
    respx.route(host=HOST, path="/drive/v3/files/f2/permissions").respond(403)
    drive = GoogleDrive(api, DRIVE)
    assert await drive.principals("f1") == [
        "anyone",
        "domain:corp.test",
        "email:ann@corp.test",
        "group:google_drive:team@corp.test",
    ]
    assert await drive.principals("f2") == []
    with pytest.raises(ObjectNotFoundError):
        await drive.principals("../about")


def test_share_token_is_unpadded_base64url() -> None:
    """The shares API token is u! and the unpadded base64url of the link."""
    link = "https://contoso.sharepoint.com/:f:/s/team/Eabc?e=1"
    token = share_token(link)
    encoded = token.removeprefix("u!")
    assert token.startswith("u!")
    assert "=" not in encoded
    assert base64.urlsafe_b64decode(encoded + "=" * (-len(encoded) % 4)).decode() == link
    with pytest.raises(FolderNotFoundError):
        share_token("ftp://contoso.test/folder")


@respx.mock
async def test_graph_grants_map_users_and_groups_only(api: AuthorizedApi) -> None:
    """Direct user and group grants map; sharing links and unknown users grant nothing."""
    user_id = "0f8c5a59-4b1e-4c2a-9a55-8d2b4a6f1e01"
    respx.route(host=GRAPH_HOST, path="/v1.0/drives/b!drive/items/i1/permissions").respond(
        200,
        json={
            "value": [
                {"grantedToV2": {"user": {"id": user_id}}},
                {"grantedToV2": {"user": {"email": "Bo@Corp.test"}}},
                {"grantedToV2": {"group": {"id": "G-1"}}},
                {"grantedToV2": {"siteGroup": {"id": "7"}}},
                {"link": {"scope": "anonymous"}, "grantedToIdentitiesV2": []},
                {"grantedToV2": {"user": {"id": "not-a-guid"}}},
            ]
        },
    )
    lookup = respx.route(host=GRAPH_HOST, path=f"/v1.0/users/{user_id}").respond(
        200, json={"mail": "Ann@Corp.test"}
    )
    drive = GraphDrive(api, GRAPH, ROOT)
    assert await drive.principals("i1") == [
        "email:ann@corp.test",
        "email:bo@corp.test",
        "group:microsoft:7",
        "group:microsoft:g-1",
    ]
    await drive.principals("i1")
    assert lookup.call_count == 1


@respx.mock
async def test_graph_refuses_foreign_paging_links(api: AuthorizedApi) -> None:
    """A next link to another host is refused instead of followed."""
    respx.route(host=GRAPH_HOST, path="/v1.0/drives/b!drive/items/root/children").respond(
        200, json={"value": [], "@odata.nextLink": "https://evil.test/steal"}
    )
    drive = GraphDrive(api, GRAPH, ROOT)
    with pytest.raises(Exception, match="foreign link"):
        _ = [item async for item in drive.children("root")]


@respx.mock
async def test_graph_download_refuses_private_redirects(api: AuthorizedApi) -> None:
    """A redirect to a loopback address is refused unless insecure development is on."""
    respx.get(f"{GRAPH}/drives/b!drive/items/i1/content").respond(
        302, headers={"Location": "https://127.0.0.1/file"}
    )
    plain = respx.get("https://127.0.0.1/file").respond(200, content=b"data")
    with pytest.raises(EndpointNotAllowedError):
        _ = [chunk async for chunk in GraphDrive(api, GRAPH, ROOT).download("i1", None)]
    assert plain.call_count == 0
    insecure = GraphDrive(api, GRAPH, ROOT, allow_insecure=True)
    assert b"".join([chunk async for chunk in insecure.download("i1", None)]) == b"data"
    assert "authorization" not in plain.calls[0].request.headers
