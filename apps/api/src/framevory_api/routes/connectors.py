from dataclasses import asdict
from urllib.parse import urlencode
from uuid import UUID

from fastapi import APIRouter, status
from fastapi.responses import RedirectResponse

from framevory.audit.models import AuditResult
from framevory.audit.service import AuditEntry
from framevory.common.errors import DomainError
from framevory.connectors.apps import AppInput
from framevory.connectors.oauth import ConnectFailedError
from framevory.orgs.models import Role
from framevory.sources.connect import ConnectRequest
from framevory.sources.models import CLOUD_KINDS, SourceKind
from framevory_api.deps import Db, InstanceAdmin, MaybePrincipal, Member, ServicesDep
from framevory_api.services import Services
from framevory_api.storage_schemas import (
    AuthorizeOut,
    CloudConnect,
    CloudProvider,
    ConnectorAppIn,
    ConnectorAppOut,
    ConnectorAppsOut,
    ConnectorOut,
    SourcePermissions,
    SourcePrincipalOut,
)

router = APIRouter(tags=["sources"])
CALLBACK_PATH = "/api/v1/connectors/oauth/callback"


def _callback_uri(services: Services) -> str:
    """Return the redirect URI registered in the provider apps."""
    return services.public_link(CALLBACK_PATH)


@router.get("/orgs/{org_id}/connectors")
async def list_connectors(access: Member, services: ServicesDep) -> list[ConnectorOut]:
    """List the cloud providers and whether each one has an app; admins only."""
    access.require(Role.ADMIN)
    available = await services.connectors.available()
    return [
        ConnectorOut(provider=kind, configured=kind in available) for kind in sorted(CLOUD_KINDS)
    ]


@router.get("/admin/connectors")
async def list_connector_apps(
    admin: InstanceAdmin, services: ServicesDep, db: Db
) -> ConnectorAppsOut:
    """Show the OAuth app of every cloud provider without its secret."""
    views = await services.connector_apps.views(db)
    return ConnectorAppsOut(
        redirect_uri=_callback_uri(services),
        apps=[ConnectorAppOut(**asdict(view)) for view in views],
    )


@router.put("/admin/connectors/{provider}")
async def set_connector_app(
    provider: CloudProvider,
    body: ConnectorAppIn,
    admin: InstanceAdmin,
    services: ServicesDep,
    db: Db,
) -> ConnectorAppOut:
    """Enter or change the OAuth app of a provider; it replaces the configuration file."""
    value = AppInput(client_id=body.client_id, client_secret=body.client_secret, tenant=body.tenant)
    view = await services.connector_apps.save(db, admin.user_id, SourceKind(provider), value)
    return ConnectorAppOut(**asdict(view))


@router.delete("/admin/connectors/{provider}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_connector_app(
    provider: CloudProvider, admin: InstanceAdmin, services: ServicesDep, db: Db
) -> None:
    """Remove an entered app; an app in the configuration file serves again."""
    await services.connector_apps.delete(db, admin.user_id, SourceKind(provider))


@router.post("/orgs/{org_id}/sources/connect")
async def connect_source(
    body: CloudConnect, access: Member, services: ServicesDep, db: Db
) -> AuthorizeOut:
    """Start connecting a cloud folder; the admin grants read access at the provider."""
    request = ConnectRequest(
        provider=SourceKind(body.provider),
        name=body.name,
        folder_url=body.folder_url,
        access=body.access,
        group_ids=body.group_ids,
        upstream_acl=body.permissions == SourcePermissions.UPSTREAM,
    )
    url = await services.cloud_connect.start(db, access, request, _callback_uri(services))
    return AuthorizeOut(authorize_url=url)


@router.post("/orgs/{org_id}/sources/{source_id}/reconnect")
async def reconnect_source(
    source_id: UUID, access: Member, services: ServicesDep, db: Db
) -> AuthorizeOut:
    """Start granting a new token to a cloud source; admins only."""
    url = await services.cloud_connect.start_reconnect(
        db, access, source_id, _callback_uri(services)
    )
    return AuthorizeOut(authorize_url=url)


@router.get("/orgs/{org_id}/sources/{source_id}/principals")
async def list_source_principals(
    source_id: UUID, access: Member, services: ServicesDep, db: Db
) -> list[SourcePrincipalOut]:
    """List the upstream groups and domains of a source's files; admins only."""
    rows = await services.sources.principals(db, access, source_id)
    return [
        SourcePrincipalOut(principal=row.principal, files=row.files, group_ids=row.group_ids)
        for row in rows
    ]


@router.get("/connectors/oauth/callback")
async def connect_callback(
    principal: MaybePrincipal,
    services: ServicesDep,
    db: Db,
    code: str | None = None,
    state: str | None = None,
    error: str | None = None,
) -> RedirectResponse:
    """Finish a connection and return the browser to the sources page of the organization."""
    if principal is None:
        return RedirectResponse(services.public_link("/login"), 302)
    flow, slug = None, None
    try:
        if not state:
            raise ConnectFailedError("The provider did not return the authorization state")
        flow = await services.cloud_connect.take(state)
        access = await services.cloud_connect.access(db, principal.user_id, flow)
        slug = await services.sources.org_slug(db, access.tenant_id)
        if error or not code:
            raise ConnectFailedError("The provider did not grant access")
        async with db.begin_nested():
            source = await services.cloud_connect.complete(
                db, access, flow, code=code, redirect_uri=_callback_uri(services)
            )
    except DomainError as exc:
        await services.audit.record_now(
            AuditEntry(
                "source.connect",
                AuditResult.FAILURE,
                tenant_id=UUID(flow.tenant_id) if flow is not None else None,
                actor_user_id=principal.user_id,
                details={"reason": exc.code},
            )
        )
        target = f"/org-admin/{slug}/sources" if slug else "/"
        query = urlencode({"connect_error": exc.code})
        return RedirectResponse(services.public_link(f"{target}?{query}"), 302)
    query = urlencode({"connected": str(source.id)})
    return RedirectResponse(services.public_link(f"/org-admin/{slug}/sources?{query}"), 302)
