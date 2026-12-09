from httpx import ASGITransport, AsyncClient
from redis.asyncio import Redis

from framevory import __version__
from framevory.config.schema import FramevoryConfig, InstanceConfig
from framevory.config.secrets import SecretResolver
from framevory_api.app import create_app
from integration.support import ClientFactory

SOURCE = "https://code.example.com/studio/framevory"


async def test_about_is_public_without_source_address(new_client: ClientFactory) -> None:
    """Anyone can read the version and license; the source address is empty by default."""
    response = await new_client().get("about")
    assert response.status_code == 200
    assert response.json() == {
        "name": "Framevory",
        "version": __version__,
        "license": "AGPL-3.0-only",
        "source_url": None,
    }


async def test_about_reports_configured_source_address(
    config: FramevoryConfig, secrets: SecretResolver, migrated: None, redis: Redis
) -> None:
    """An operator who runs changed code points people to that code."""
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
