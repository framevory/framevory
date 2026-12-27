from typing import Any
from uuid import UUID

from fastapi import APIRouter, status
from sqlalchemy.ext.asyncio import AsyncSession

from framevory.orgs.access import OrgAccess
from framevory.orgs.models import Role
from framevory.sources.models import Source, SourceAccess, SourceKind, SourceStatus
from framevory.sources.service import LocalSettings, SourceChanges
from framevory.storage.external import S3Credentials, S3Settings
from framevory_api.deps import Db, Member, ServicesDep
from framevory_api.services import Services
from framevory_api.storage_schemas import (
    LocalRootOut,
    LocalSourceCreate,
    SourceCreate,
    SourceOut,
    SourcePermissions,
    SourceUpdate,
)

router = APIRouter(prefix="/orgs/{org_id}", tags=["sources"])


async def _source_out(
    services: Services, db: AsyncSession, access: OrgAccess, source: Source
) -> SourceOut:
    """Describe a source; only admins see where it points."""
    admin = access.role == Role.ADMIN
    settings: dict[str, Any] = dict(source.settings) if admin else {}
    return SourceOut(
        id=source.id,
        kind=SourceKind(source.kind),
        name=source.name,
        settings=settings,
        access=SourceAccess(source.access),
        group_ids=await services.sources.grants(db, source.id) if admin else [],
        permissions=SourcePermissions.UPSTREAM if source.upstream_acl else SourcePermissions.SOURCE,
        status=SourceStatus(source.status),
        last_error_code=source.last_error_code,
        last_sync_at=source.last_sync_at,
        created_at=source.created_at,
    )


@router.get("/local-roots")
async def list_local_roots(access: Member, services: ServicesDep, db: Db) -> list[LocalRootOut]:
    """List the server folders that the organization may add; admins only."""
    access.require(Role.ADMIN)
    slug = await services.sources.org_slug(db, access.tenant_id)
    return [
        LocalRootOut(id=root.id, display_name=root.display_name)
        for root in services.sources.local_roots(slug)
    ]


@router.get("/sources")
async def list_sources(access: Member, services: ServicesDep, db: Db) -> list[SourceOut]:
    """List the sources the member may see."""
    sources = await services.sources.list_sources(db, access)
    return [await _source_out(services, db, access, source) for source in sources]


@router.post("/sources", status_code=status.HTTP_201_CREATED)
async def create_source(
    body: SourceCreate, access: Member, services: ServicesDep, db: Db
) -> SourceOut:
    """Add a local folder or an external bucket; admins only."""
    if isinstance(body, LocalSourceCreate):
        source = await services.sources.create_local(
            db,
            access,
            body.name,
            LocalSettings(root_id=body.root_id, subpath=body.subpath),
            body.access,
            body.group_ids,
        )
    else:
        source = await services.sources.create_s3(
            db,
            access,
            body.name,
            S3Settings(
                endpoint=body.endpoint,
                region=body.region,
                bucket=body.bucket,
                prefix=body.prefix,
                path_style=body.path_style,
            ),
            S3Credentials(access_key=body.access_key, secret_key=body.secret_key),
            body.access,
            body.group_ids,
        )
    return await _source_out(services, db, access, source)


@router.get("/sources/{source_id}")
async def get_source(source_id: UUID, access: Member, services: ServicesDep, db: Db) -> SourceOut:
    """Return one source."""
    source = await services.sources.get(db, access, source_id)
    return await _source_out(services, db, access, source)


@router.patch("/sources/{source_id}")
async def update_source(
    source_id: UUID, body: SourceUpdate, access: Member, services: ServicesDep, db: Db
) -> SourceOut:
    """Rename, pause, restrict or rotate the keys of a source; admins only."""
    credentials = (
        S3Credentials(access_key=body.access_key, secret_key=body.secret_key)
        if body.access_key is not None and body.secret_key is not None
        else None
    )
    source = await services.sources.update(
        db,
        access,
        source_id,
        SourceChanges(
            name=body.name,
            access=body.access,
            group_ids=body.group_ids,
            paused=body.paused,
            credentials=credentials,
            upstream_acl=None
            if body.permissions is None
            else body.permissions == SourcePermissions.UPSTREAM,
        ),
    )
    return await _source_out(services, db, access, source)


@router.delete("/sources/{source_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_source(source_id: UUID, access: Member, services: ServicesDep, db: Db) -> None:
    """Remove a source and its asset records; the files are not touched."""
    await services.sources.delete(db, access, source_id)


@router.post("/sources/{source_id}/test", status_code=status.HTTP_204_NO_CONTENT)
async def test_source(source_id: UUID, access: Member, services: ServicesDep, db: Db) -> None:
    """Check that a source can be reached and read; admins only."""
    await services.sources.test(db, access, source_id)


@router.post("/sources/{source_id}/sync", status_code=status.HTTP_202_ACCEPTED)
async def sync_source(source_id: UUID, access: Member, services: ServicesDep, db: Db) -> None:
    """Queue a scan of a source; admins only."""
    await services.sources.request_sync(db, access, source_id)
