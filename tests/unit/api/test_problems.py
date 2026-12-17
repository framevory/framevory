from httpx import ASGITransport, AsyncClient

from framevory.ai.errors import AiProviderError, AiUnavailableError
from framevory_api.app import create_app


async def test_unknown_route_returns_problem_with_new_request_id() -> None:
    """Errors use problem details and unsafe incoming request ids are replaced."""
    transport = ASGITransport(app=create_app())
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.get("/api/v1/missing", headers={"X-Request-ID": "bad id\n"})
    body = response.json()
    assert response.status_code == 404
    assert response.headers["content-type"] == "application/problem+json"
    assert body["code"] == "not_found"
    assert body["request_id"] == response.headers["X-Request-ID"]
    assert body["request_id"] != "bad id\n"


async def test_ai_errors_map_to_gateway_statuses() -> None:
    """Provider outages are 503 with a retry hint; provider refusals are 502."""
    app = create_app()

    @app.get("/busy")
    async def busy() -> None:
        raise AiUnavailableError("busy", code="ai_rate_limited", retry_after=12.2)

    @app.get("/refused")
    async def refused() -> None:
        raise AiProviderError("bad key", code="ai_auth_failed")

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        busy_response = await client.get("/busy")
        refused_response = await client.get("/refused")
    assert busy_response.status_code == 503
    assert busy_response.headers["Retry-After"] == "13"
    assert busy_response.json()["code"] == "ai_rate_limited"
    assert refused_response.status_code == 502
    assert refused_response.json()["code"] == "ai_auth_failed"
