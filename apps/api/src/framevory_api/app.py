from fastapi import FastAPI

from framevory import __version__
from framevory_api.routes import health

API_PREFIX = "/api/v1"


def create_app() -> FastAPI:
    """Build the API application."""
    app = FastAPI(
        title="Framevory API",
        version=__version__,
        openapi_url=f"{API_PREFIX}/openapi.json",
        docs_url=f"{API_PREFIX}/docs",
        redoc_url=None,
    )
    app.include_router(health.router, prefix=API_PREFIX)
    return app
