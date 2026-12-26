import json
from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass
from itertools import chain, count
from typing import Annotated, Any
from uuid import UUID

from pydantic import AnyHttpUrl, BaseModel, ConfigDict, Field, StringConstraints
from sqlalchemy import delete, func, or_, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from framevory.assets.models import Asset, AssetStatus
from framevory.audit.models import AuditResult
from framevory.audit.service import AuditEntry, AuditLog
from framevory.common.crypto import SecretBox, SecretBoxError
from framevory.common.egress import check_endpoint
from framevory.common.errors import ConflictError, InvalidInputError, NotFoundError
from framevory.common.ids import uuid7
from framevory.config.schema import BucketName, LocalRootConfig, StorageConfig
from framevory.connectors.base import CloudDrive
from framevory.connectors.http import FolderNotFoundError
from framevory.connectors.service import CloudSettings, Connectors
from framevory.jobs.service import JobQueue, JobRequest
from framevory.media.cleanup import cleanup_jobs
from framevory.media.models import Derivative
from framevory.orgs.access import OrgAccess
from framevory.orgs.models import Group, Organization, Role
from framevory.sources.access import visible_source_ids
from framevory.sources.models import (
    CLOUD_KINDS,
    AssetPrincipal,
    GroupPrincipal,
    Source,
    SourceAccess,
    SourceGrant,
    SourceKind,
    SourceStatus,
    credentials_context,
)
from framevory.storage.local import LocalFolderReader, relative_parts
from framevory.storage.managed import ManagedStore
from framevory.storage.ports import SourceReader
from framevory.storage.s3 import S3Location, S3SourceReader, open_bucket

MANAGED_SOURCE_NAME = "Uploads"
MANAGED_LOCK_KEY = 7_270_002  # arbitrary advisory lock id reserved for upload sources
MAX_LISTED_PRINCIPALS = 500
SYNC_QUEUE = "sync"

S3Prefix = Annotated[str, StringConstraints(max_length=1024, pattern=r"^([^/\x00][^\x00]*)?$")]


@dataclass(frozen=True)
class SourcePrincipal:
    """An upstream group or domain, how many files it reads and the groups mapped to it."""

    principal: str
    files: int
    group_ids: list[UUID]


@dataclass(frozen=True)
class CloudSharing:
    """Who sees a new cloud source: its access mode, groups and upstream permission mode."""

    access: SourceAccess
    group_ids: Sequence[UUID]
    upstream_acl: bool


def sync_job(tenant_id: UUID, source_id: UUID) -> JobRequest:
    """Describe a scan of one source; a scan already waiting or running is reused."""
    return JobRequest(
        kind="source.sync",
        queue=SYNC_QUEUE,
        idempotency_key=f"source.sync:{source_id}",
        tenant_id=tenant_id,
        payload={"source_id": str(source_id)},
    )


class LocalSettings(BaseModel):
    """Which configured root and which folder inside it a local source reads."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    root_id: str
    subpath: str = ""


class S3Settings(BaseModel):
    """Where an external bucket is; credentials are stored apart, encrypted."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    endpoint: AnyHttpUrl
    region: str = Field(default="us-east-1", min_length=1, max_length=64)
    bucket: BucketName
    prefix: S3Prefix = ""
    path_style: bool = True


class S3Credentials(BaseModel):
    """Access key pair for an external bucket."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    access_key: str = Field(min_length=1, max_length=256)
    secret_key: str = Field(min_length=1, max_length=256)


@dataclass(frozen=True)
class SourceChanges:
    """Fields of a source to change; None keeps the current value."""

    name: str | None = None
    access: SourceAccess | None = None
    group_ids: Sequence[UUID] | None = None
    paused: bool | None = None
    credentials: S3Credentials | None = None
    upstream_acl: bool | None = None


class SourceService:
    """Places that hold an organization's originals and who may see them."""

    def __init__(
        self,
        config: StorageConfig,
        box: SecretBox,
        managed: ManagedStore | None,
        jobs: JobQueue,
        audit: AuditLog,
        connectors: Connectors,
    ) -> None:
        self._config = config
        self._box = box
        self._managed = managed
        self._jobs = jobs
        self._audit = audit
        self._connectors = connectors

    @staticmethod
    async def org_slug(db: AsyncSession, tenant_id: UUID) -> str:
        """Return the slug that local root permissions refer to."""
        slug = await db.scalar(select(Organization.slug).where(Organization.id == tenant_id))
        if slug is None:
            raise NotFoundError("Organization not found")
        return slug

    def local_roots(self, slug: str) -> list[LocalRootConfig]:
        """Return the configured local roots that an organization may use."""
        return [root for root in self._config.local_roots if slug in root.organizations]

    async def list_sources(self, db: AsyncSession, access: OrgAccess) -> Sequence[Source]:
        """Return the sources the member may see."""
        return (
            await db.scalars(
                select(Source)
                .where(Source.id.in_(visible_source_ids(access)))
                .order_by(Source.name)
            )
        ).all()

    async def get(self, db: AsyncSession, access: OrgAccess, source_id: UUID) -> Source:
        """Return a visible source of the organization or raise not found."""
        source = await db.scalar(
            select(Source).where(Source.id == source_id, Source.id.in_(visible_source_ids(access)))
        )
        if source is None:
            raise NotFoundError("Source not found")
        return source

    async def grants(self, db: AsyncSession, source_id: UUID) -> list[UUID]:
        """Return the groups that can see a restricted source."""
        return list(
            await db.scalars(select(SourceGrant.group_id).where(SourceGrant.source_id == source_id))
        )

    async def ensure_managed(self, db: AsyncSession, access: OrgAccess) -> Source:
        """Return the organization's upload source, creating it on first use.

        A lock per organization keeps parallel first uploads from creating it twice.
        """
        source = await self._find_managed(db, access.tenant_id)
        if source is not None:
            return source
        await db.execute(
            text("SELECT pg_advisory_xact_lock(:key, hashtext(:tenant))"),
            {"key": MANAGED_LOCK_KEY, "tenant": str(access.tenant_id)},
        )
        source = await self._find_managed(db, access.tenant_id)
        if source is None:
            source = Source(
                tenant_id=access.tenant_id,
                kind=SourceKind.MANAGED,
                name=await self._free_managed_name(db, access.tenant_id),
                settings={},
                created_by=access.user_id,
            )
            db.add(source)
            await db.flush()
        return source

    @staticmethod
    async def _find_managed(db: AsyncSession, tenant_id: UUID) -> Source | None:
        """Return the upload source of an organization, if it exists."""
        return await db.scalar(
            select(Source).where(Source.tenant_id == tenant_id, Source.kind == SourceKind.MANAGED)
        )

    @staticmethod
    async def _free_managed_name(db: AsyncSession, tenant_id: UUID) -> str:
        """Return Uploads, or the first numbered name that no other source uses."""
        taken = set(
            await db.scalars(
                select(Source.name).where(
                    Source.tenant_id == tenant_id, Source.name.startswith(MANAGED_SOURCE_NAME)
                )
            )
        )
        names = chain([MANAGED_SOURCE_NAME], (f"{MANAGED_SOURCE_NAME} {n}" for n in count(2)))
        return next(name for name in names if name not in taken)

    async def create_local(
        self,
        db: AsyncSession,
        access: OrgAccess,
        name: str,
        settings: LocalSettings,
        mode: SourceAccess,
        group_ids: Sequence[UUID],
    ) -> Source:
        """Add a read-only server folder; admins only."""
        access.require(Role.ADMIN)
        root = self._local_root(await self.org_slug(db, access.tenant_id), settings.root_id)
        LocalFolderReader.under(root.path, settings.subpath)
        subpath = "/".join(relative_parts(settings.subpath)) if settings.subpath else ""
        source = await self._add(
            db, access, SourceKind.LOCAL, name, {"root_id": root.id, "subpath": subpath}, mode
        )
        await self._set_grants(db, access, source, mode, group_ids)
        await self._enqueue_sync(db, source)
        return source

    async def create_s3(
        self,
        db: AsyncSession,
        access: OrgAccess,
        name: str,
        settings: S3Settings,
        credentials: S3Credentials,
        mode: SourceAccess,
        group_ids: Sequence[UUID],
    ) -> Source:
        """Add an external bucket that Framevory only reads; admins only."""
        access.require(Role.ADMIN)
        await check_endpoint(
            str(settings.endpoint), allow_private=self._config.allow_private_endpoints
        )
        prefix = (
            settings.prefix
            if not settings.prefix or settings.prefix.endswith("/")
            else (settings.prefix + "/")
        )
        stored = settings.model_copy(update={"prefix": prefix}).model_dump(mode="json")
        source = await self._add(db, access, SourceKind.S3, name, stored, mode)
        source.credentials = self._box.seal(
            credentials.model_dump_json().encode(), context=credentials_context(source)
        )
        await self._set_grants(db, access, source, mode, group_ids)
        await self._enqueue_sync(db, source)
        return source

    async def create_cloud(
        self,
        db: AsyncSession,
        access: OrgAccess,
        kind: SourceKind,
        name: str,
        settings: CloudSettings,
        refresh_token: str,
        sharing: CloudSharing,
    ) -> Source:
        """Add a cloud folder that Framevory reads with a sealed refresh token; admins only."""
        access.require(Role.ADMIN)
        stored = settings.model_dump(mode="json")
        source = await self._add(db, access, kind, name, stored, sharing.access)
        source.credentials = self._connectors.seal(source, refresh_token)
        source.upstream_acl = sharing.upstream_acl
        await self._set_grants(db, access, source, sharing.access, sharing.group_ids)
        await self._enqueue_sync(db, source)
        return source

    async def reconnect(
        self,
        db: AsyncSession,
        access: OrgAccess,
        source_id: UUID,
        drive: CloudDrive,
        refresh_token: str,
    ) -> Source:
        """Replace the token of a cloud source after the new account proves it reads the folder."""
        access.require(Role.ADMIN)
        source = await self.get(db, access, source_id)
        if source.kind not in CLOUD_KINDS:
            raise ConflictError("Only cloud sources can be reconnected", code="not_cloud_source")
        settings = self._connectors.settings(source)
        try:
            folder = await drive.item(settings.root_id)
        except NotFoundError as exc:
            raise FolderNotFoundError("The account cannot read the folder") from exc
        if folder.removed or not folder.is_folder:
            raise FolderNotFoundError("The account cannot read the folder")
        account = await drive.account()
        source.settings = settings.model_copy(update={"account": account}).model_dump(mode="json")
        source.credentials = self._connectors.seal(source, refresh_token)
        source.last_error_code = None
        if source.status == SourceStatus.ERROR:
            source.status = SourceStatus.ACTIVE
        await self._record(db, access, "source.reconnect", source.id)
        await self._enqueue_sync(db, source)
        return source

    async def principals(
        self, db: AsyncSession, access: OrgAccess, source_id: UUID
    ) -> list[SourcePrincipal]:
        """Return the upstream groups and domains of a source's files and their mapped groups."""
        access.require(Role.ADMIN)
        source = await self.get(db, access, source_id)
        shared = or_(
            AssetPrincipal.principal.startswith("group:"),
            AssetPrincipal.principal.startswith("domain:"),
        )
        rows = (
            await db.execute(
                select(AssetPrincipal.principal, func.count())
                .join(
                    Asset,
                    (Asset.tenant_id == AssetPrincipal.tenant_id)
                    & (Asset.id == AssetPrincipal.asset_id),
                )
                .where(
                    Asset.tenant_id == access.tenant_id,
                    Asset.source_id == source.id,
                    Asset.status.not_in((AssetStatus.MISSING, AssetStatus.DELETED)),
                    shared,
                )
                .group_by(AssetPrincipal.principal)
                .order_by(func.count().desc(), AssetPrincipal.principal)
                .limit(MAX_LISTED_PRINCIPALS)
            )
        ).all()
        mapped: dict[str, list[UUID]] = {}
        for principal, group_id in await db.execute(
            select(GroupPrincipal.principal, GroupPrincipal.group_id)
            .where(
                GroupPrincipal.tenant_id == access.tenant_id,
                GroupPrincipal.principal.in_([principal for principal, _ in rows]),
            )
            .order_by(GroupPrincipal.group_id)
        ):
            mapped.setdefault(principal, []).append(group_id)
        return [
            SourcePrincipal(principal, files, mapped.get(principal, []))
            for principal, files in rows
        ]

    async def check_new(
        self, db: AsyncSession, access: OrgAccess, name: str, group_ids: Sequence[UUID]
    ) -> None:
        """Refuse a taken name or unknown groups before an admin leaves to authorize."""
        access.require(Role.ADMIN)
        await self._ensure_name_free(db, access, name)
        await self._check_groups(db, access, set(group_ids))

    async def update(
        self, db: AsyncSession, access: OrgAccess, source_id: UUID, changes: SourceChanges
    ) -> Source:
        """Rename, pause or change who sees a source; admins only."""
        access.require(Role.ADMIN)
        source = await self.get(db, access, source_id)
        if changes.name is not None and changes.name.strip() != source.name:
            await self._ensure_name_free(db, access, changes.name)
            source.name = changes.name.strip()
        if changes.credentials is not None and source.kind == SourceKind.S3:
            source.credentials = self._box.seal(
                changes.credentials.model_dump_json().encode(),
                context=credentials_context(source),
            )
        if changes.paused is not None and source.kind != SourceKind.MANAGED:
            source.status = SourceStatus.PAUSED if changes.paused else SourceStatus.ACTIVE
        upstream = changes.upstream_acl
        if upstream is not None and source.kind in CLOUD_KINDS and upstream != source.upstream_acl:
            source.upstream_acl = upstream
            source.full_scan_at = None
            if source.status != SourceStatus.PAUSED:
                await self._enqueue_sync(db, source)
        mode = changes.access or SourceAccess(source.access)
        if changes.access is not None or changes.group_ids is not None:
            current = await self.grants(db, source.id)
            await self._set_grants(
                db,
                access,
                source,
                mode,
                current if changes.group_ids is None else changes.group_ids,
            )
        await self._record(db, access, "source.update", source.id)
        return source

    async def delete(self, db: AsyncSession, access: OrgAccess, source_id: UUID) -> None:
        """Remove a source, its asset records and their derivatives; the files are not touched."""
        access.require(Role.ADMIN)
        source = await self.get(db, access, source_id)
        if source.kind == SourceKind.MANAGED:
            raise ConflictError("The upload source cannot be removed", code="managed_source")
        indexed = await db.scalars(
            select(Derivative.asset_id)
            .join(
                Asset,
                (Asset.tenant_id == Derivative.tenant_id) & (Asset.id == Derivative.asset_id),
            )
            .where(Asset.tenant_id == access.tenant_id, Asset.source_id == source_id)
            .distinct()
        )
        for request in cleanup_jobs(access.tenant_id, source_id, list(indexed)):
            await self._jobs.enqueue(db, request)
        if source.kind in CLOUD_KINDS:
            await self._connectors.revoke(source)
        await db.delete(source)
        await self._record(db, access, "source.delete", source_id)

    async def test(self, db: AsyncSession, access: OrgAccess, source_id: UUID) -> None:
        """Check that a source can be reached and read; admins only."""
        access.require(Role.ADMIN)
        source = await self.get(db, access, source_id)
        async with self.open_reader(source, await self.org_slug(db, access.tenant_id)) as reader:
            await reader.check()

    async def request_sync(self, db: AsyncSession, access: OrgAccess, source_id: UUID) -> None:
        """Queue a scan of a source; admins only."""
        access.require(Role.ADMIN)
        access.require_active()
        source = await self.get(db, access, source_id)
        if source.kind == SourceKind.MANAGED:
            raise ConflictError("The upload source does not need a scan", code="not_syncable")
        if source.status == SourceStatus.PAUSED:
            raise ConflictError("The source is paused", code="source_paused")
        await self._enqueue_sync(db, source)
        await self._record(db, access, "source.sync_request", source.id)

    @asynccontextmanager
    async def open_reader(self, source: Source, org_slug: str) -> AsyncIterator[SourceReader]:
        """Open read access to a source's files with the current policy."""
        if source.kind == SourceKind.MANAGED:
            if self._managed is None:
                raise InvalidInputError("Managed storage is not available", code="not_supported")
            yield self._managed.reader(source.tenant_id)
            return
        if source.kind in CLOUD_KINDS:
            yield await self._connectors.reader(source)
            return
        if source.kind == SourceKind.LOCAL:
            settings = LocalSettings.model_validate(source.settings)
            root = self._local_root(org_slug, settings.root_id)
            yield LocalFolderReader.under(root.path, settings.subpath)
            return
        s3 = S3Settings.model_validate(source.settings)
        allow_private = self._config.allow_private_endpoints
        await check_endpoint(str(s3.endpoint), allow_private=allow_private)
        if source.credentials is None:
            raise InvalidInputError("The source has no credentials", code="missing_credentials")
        try:
            sealed = self._box.open(source.credentials, context=credentials_context(source))
        except SecretBoxError as exc:
            raise InvalidInputError(
                "The stored credentials cannot be read; enter them again",
                code="credentials_unreadable",
            ) from exc
        keys = S3Credentials.model_validate(json.loads(sealed))
        location = S3Location(
            endpoint=str(s3.endpoint).rstrip("/"),
            region=s3.region,
            bucket=s3.bucket,
            path_style=s3.path_style,
            access_key=keys.access_key,
            secret_key=keys.secret_key,
        )
        async with open_bucket(location, guard_egress=True, allow_private=allow_private) as bucket:
            yield S3SourceReader(bucket, s3.prefix)

    def _local_root(self, org_slug: str, root_id: str) -> LocalRootConfig:
        """Return a local root that the organization may use."""
        for root in self.local_roots(org_slug):
            if root.id == root_id:
                return root
        raise NotFoundError("Local folder not found", code="local_root_not_found")

    async def _add(
        self,
        db: AsyncSession,
        access: OrgAccess,
        kind: SourceKind,
        name: str,
        settings: dict[str, Any],
        mode: SourceAccess,
    ) -> Source:
        """Insert a source with a unique name; a suspended organization adds none."""
        access.require_active()
        await self._ensure_name_free(db, access, name)
        source = Source(
            id=uuid7(),
            tenant_id=access.tenant_id,
            kind=kind,
            name=name.strip(),
            settings=settings,
            access=mode,
            created_by=access.user_id,
        )
        db.add(source)
        await db.flush()
        await self._record(db, access, "source.create", source.id, {"kind": kind})
        return source

    async def _set_grants(
        self,
        db: AsyncSession,
        access: OrgAccess,
        source: Source,
        mode: SourceAccess,
        group_ids: Sequence[UUID],
    ) -> None:
        """Replace the groups of a restricted source; open sources keep no grants."""
        wanted = set(group_ids) if mode == SourceAccess.RESTRICTED else set()
        await self._check_groups(db, access, wanted)
        source.access = mode
        await db.execute(delete(SourceGrant).where(SourceGrant.source_id == source.id))
        db.add_all(
            SourceGrant(tenant_id=access.tenant_id, source_id=source.id, group_id=group_id)
            for group_id in sorted(wanted)
        )

    @staticmethod
    async def _check_groups(db: AsyncSession, access: OrgAccess, wanted: set[UUID]) -> None:
        """Refuse groups that are not in the organization."""
        if not wanted:
            return
        found = set(
            await db.scalars(
                select(Group.id).where(Group.tenant_id == access.tenant_id, Group.id.in_(wanted))
            )
        )
        if found != wanted:
            raise NotFoundError("Group not found")

    async def _enqueue_sync(self, db: AsyncSession, source: Source) -> None:
        """Queue a scan unless one is already waiting or running."""
        await self._jobs.enqueue(db, sync_job(source.tenant_id, source.id))

    async def _ensure_name_free(self, db: AsyncSession, access: OrgAccess, name: str) -> None:
        """Refuse a source name already used in the organization."""
        taken = await db.scalar(
            select(Source.id).where(
                Source.tenant_id == access.tenant_id, Source.name == name.strip()
            )
        )
        if taken is not None:
            raise ConflictError("A source with this name already exists", code="source_name_taken")

    async def _record(
        self,
        db: AsyncSession,
        access: OrgAccess,
        action: str,
        source_id: UUID,
        details: dict[str, str] | None = None,
    ) -> None:
        """Audit a source change."""
        await self._audit.record(
            db,
            AuditEntry(
                action,
                AuditResult.SUCCESS,
                tenant_id=access.tenant_id,
                actor_user_id=access.user_id,
                target_type="source",
                target_id=str(source_id),
                details=details or {},
            ),
        )
