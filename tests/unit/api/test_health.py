from httpx import ASGITransport, AsyncClient

from framevory_api.app import create_app


async def test_health_reports_ok() -> None:
    """The liveness endpoint answers without dependencies."""
    transport = ASGITransport(app=create_app())
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.get("/api/v1/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


async def test_openapi_is_served_under_prefix() -> None:
    """The OpenAPI document is served under the API prefix."""
    transport = ASGITransport(app=create_app())
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.get("/api/v1/openapi.json")
    assert response.status_code == 200
    assert response.json()["info"]["title"] == "Framevory API"
