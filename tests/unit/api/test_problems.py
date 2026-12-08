from httpx import ASGITransport, AsyncClient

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
