from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from framevory import __version__
from framevory.config.loader import config_path_from_env, load_config
from framevory.config.schema import FramevoryConfig
from framevory.config.secrets import SecretResolver
from framevory_api.access_log import install_query_redactor
from framevory_api.errors import install_error_handlers
from framevory_api.request_id import RequestIdMiddleware
from framevory_api.routes import (
    about,
    admin,
    ai,
    assets,
    assistant,
    audit,
    auth,
    collections,
    connectors,
    duplicates,
    events,
    exports,
    favorites,
    groups,
    health,
    home,
    invitations,
    jobs,
    me,
    metrics,
    oidc,
    orgs,
    people,
    policies,
    provisioning,
    quotas,
    search,
    search_settings,
    setup,
    shares,
    sources,
    system,
    updates,
    upload_storage,
    uploads,
)
from framevory_api.services import open_services

API_PREFIX = "/api/v1"


def create_app(
    config: FramevoryConfig | None = None, secrets: SecretResolver | None = None
) -> FastAPI:
    """Build the API application; configuration loads from the environment by default."""

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        resolved = config or load_config(config_path_from_env())
        services = await open_services(resolved, secrets or SecretResolver())
        app.state.services = services
        try:
            yield
        finally:
            await services.close()

    app = FastAPI(
        title="Framevory API",
        version=__version__,
        openapi_url=f"{API_PREFIX}/openapi.json",
        docs_url=f"{API_PREFIX}/docs",
        redoc_url=None,
        lifespan=lifespan,
    )
    install_query_redactor()
    app.add_middleware(RequestIdMiddleware)
    install_error_handlers(app)
    routers = (
        about,
        health,
        setup,
        auth,
        oidc,
        me,
        orgs,
        invitations,
        groups,
        audit,
        admin,
        sources,
        connectors,
        uploads,
        upload_storage,
        assets,
        duplicates,
        search,
        search_settings,
        assistant,
        jobs,
        ai,
        policies,
        favorites,
        collections,
        events,
        people,
        quotas,
        exports,
        provisioning,
        metrics,
        shares,
        home,
        system,
        updates,
    )
    for module in routers:
        app.include_router(module.router, prefix=API_PREFIX)
    app.include_router(shares.public_router, prefix=API_PREFIX)
    return app
