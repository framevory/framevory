import pytest
from httpx import ASGITransport, AsyncClient
from redis.asyncio import Redis

from framevory import __version__
from framevory.config.schema import FramevoryConfig, InstanceConfig
from framevory.config.secrets import SecretResolver
from framevory_api.app import create_app
from integration.support import ClientFactory

SOURCE = "https://code.example.com/studio/framevory"
IMAGE_SOURCE = "https://github.com/framevory/framevory"


async def test_about_is_public_without_source_address(
    new_client: ClientFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Anyone can read the version and license; the source address is empty by default."""
    monkeypatch.delenv("FRAMEVORY_SOURCE_URL", raising=False)
    response = await new_client().get("about")
    assert response.status_code == 200
    assert response.json() == {
        "name": "Framevory",
        "version": __version__,
        "license": "AGPL-3.0-only",
        "source_url": None,
    }


async def test_about_reports_the_image_source_address(
    new_client: ClientFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A release image links to the repository it was built from."""
    monkeypatch.setenv("FRAMEVORY_SOURCE_URL", IMAGE_SOURCE)
    body = (await new_client().get("about")).json()
    assert body["source_url"] == IMAGE_SOURCE


async def test_about_ignores_an_image_source_that_is_not_a_web_address(
    new_client: ClientFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Only an HTTP or HTTPS address becomes a link."""
    monkeypatch.setenv("FRAMEVORY_SOURCE_URL", "javascript:alert(1)")
    body = (await new_client().get("about")).json()
    assert body["source_url"] is None


async def test_about_reports_configured_source_address(
    config: FramevoryConfig,
    secrets: SecretResolver,
    migrated: None,
    redis: Redis,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An operator who runs changed code points people to that code, before the image address."""
    monkeypatch.setenv("FRAMEVORY_SOURCE_URL", IMAGE_SOURCE)
    settings = {**config.instance.model_dump(), "name": "Studio", "source_url": SOURCE}
    instance = InstanceConfig.model_validate(settings)
    app = create_app(config.model_copy(update={"instance": instance}), secrets)
    async with (
        app.router.lifespan_context(app),
        AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client,
    ):
        body = (await client.get("/api/v1/about")).json()
    assert body["name"] == "Studio"
    assert body["source_url"] == SOURCE
