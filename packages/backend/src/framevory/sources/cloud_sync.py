from collections import deque
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from uuid import UUID

from sqlalchemy import Boolean, Row, case, delete, func, literal_column, null, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from framevory.assets.models import Asset, AssetStatus
from framevory.common.errors import InvalidInputError, NotFoundError
from framevory.common.ids import uuid7
from framevory.connectors.base import CloudDrive, CloudFolder, CloudItem
from framevory.connectors.http import CursorExpiredError, FolderNotFoundError
from framevory.connectors.service import Connectors
from framevory.db.context import set_worker_context
from framevory.jobs.models import Job
from framevory.jobs.runner import LeaseKeeper, PermanentJobError
from framevory.jobs.service import JobQueue
from framevory.media.jobs import index_job
from framevory.sources.models import AssetPrincipal, Source, SourceFolder, SyncRun
from framevory.sources.runs import close_run, current_run, record_failure
from framevory.storage.media_types import media_type_for
from framevory.storage.ports import StorageUnavailableError

BATCH_SIZE = 200
GONE = (AssetStatus.MISSING, AssetStatus.DELETED)

type StoredRow = Row[UUID, str, str, str, bool]


@dataclass
class _Pass:
    """State of one synchronization of a cloud source."""

    tenant_id: UUID
    source_id: UUID
    run_id: UUID
    root: CloudFolder
    drive: CloudDrive
    upstream: bool
    lease: LeaseKeeper
    folders: set[str] = field(default_factory=set)


class CloudSyncer:
    """Keep a cloud source current from its change cursor; full scans rebuild the tree."""

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        connectors: Connectors,
        jobs: JobQueue,
        full_rescan: timedelta,
    ) -> None:
        self._session_factory = session_factory
        self._connectors = connectors
        self._jobs = jobs
        self._full_rescan = full_rescan

    async def sync(self, job: Job, source: Source) -> None:
        """Apply the changes since the last cursor, or scan the whole tree when needed."""
        tenant_id, source_id = source.tenant_id, source.id
        async with self._session_factory() as db, db.begin():
            await set_worker_context(db, tenant_id)
            run_id = (await current_run(db, source)).id
            folders = set(
                await db.scalars(
                    select(SourceFolder.folder_id).where(
                        SourceFolder.tenant_id == tenant_id, SourceFolder.source_id == source_id
                    )
                )
            )
            now = await db.scalar(select(func.now()))
        try:
            state = _Pass(
                tenant_id=tenant_id,
                source_id=source_id,
                run_id=run_id,
                root=self._connectors.settings(source).folder(),
                drive=await self._connectors.source_drive(source),
                upstream=source.upstream_acl,
                lease=LeaseKeeper(self._session_factory, self._jobs, job.id),
                folders=folders,
            )
            if self._full_scan_due(source, now) or not await self._apply_changes(
                state, source.sync_cursor or ""
            ):
                await self._full_scan(state)
        except StorageUnavailableError as exc:
            await record_failure(
                self._session_factory, tenant_id, source_id, run_id, exc.code, final=False
            )
            raise
        except (InvalidInputError, NotFoundError) as exc:
            await record_failure(
                self._session_factory, tenant_id, source_id, run_id, exc.code, final=True
            )
            raise PermanentJobError(exc.code) from exc
        async with self._session_factory() as db, db.begin():
            await set_worker_context(db, tenant_id)
            run = await db.get(SyncRun, run_id)
            if run is not None:
                await close_run(db, self._jobs, run)

    def _full_scan_due(self, source: Source, now: datetime | None) -> bool:
        """Scan everything without a cursor, or when the last full scan is too old."""
        if source.sync_cursor is None or source.full_scan_at is None or now is None:
            return True
        return source.full_scan_at < now - self._full_rescan

    async def _full_scan(self, state: _Pass) -> None:
        """List the whole tree from a fresh cursor and mark files not seen as missing."""
        cursor = await state.drive.start_cursor()
        async with self._session_factory() as db, db.begin():
            await set_worker_context(db, state.tenant_id)
            started = await db.scalar(select(func.now()))
            await db.execute(
                delete(SourceFolder).where(
                    SourceFolder.tenant_id == state.tenant_id,
                    SourceFolder.source_id == state.source_id,
                )
            )
        state.folders = set()
        await self._store(state, [], [(state.root.id, None)])
        await self._walk(state, [state.root.id])
        async with self._session_factory() as db, db.begin():
            await set_worker_context(db, state.tenant_id)
            missing = await db.execute(
                update(Asset)
                .where(
                    Asset.tenant_id == state.tenant_id,
                    Asset.source_id == state.source_id,
                    Asset.last_seen_at < started,
                    Asset.status.not_in(GONE),
                )
                .values(status=AssetStatus.MISSING)
                .returning(Asset.id)
            )
            await self._count(db, state, missing=len(missing.all()))
            await db.execute(
                update(Source)
                .where(Source.id == state.source_id)
                .values(sync_cursor=cursor, full_scan_at=func.now())
            )

    async def _apply_changes(self, state: _Pass, cursor: str) -> bool:
        """Apply change pages and store the cursor after each; False asks for a full scan."""
        while True:
            try:
                page = await state.drive.change_page(cursor)
            except CursorExpiredError:
                return False
            latest = {item.id: item for item in page.items}
            if state.root.id in latest and latest[state.root.id].removed:
                raise FolderNotFoundError("The source folder was removed")
            added = self._added_folders(state, latest.values())
            tree = state.folders | added.keys()
            if any(self._leaves_tree(state, item, tree) for item in latest.values()):
                return False
            files: list[CloudItem] = []
            gone: list[str] = []
            for item in latest.values():
                if item.is_folder and not item.removed:
                    continue
                if item.removed or item.parent_id not in tree or not media_type_for(item.name):
                    gone.append(item.id)
                else:
                    files.append(item)
            await self._store(state, files, [(item.id, item.parent_id) for item in added.values()])
            await self._mark_missing(state, gone)
            await self._walk(state, list(added))
            await self._save_cursor(state, page.cursor)
            await state.lease.beat()
            if page.done:
                return True
            cursor = page.cursor

    @staticmethod
    def _added_folders(state: _Pass, items: Iterable[CloudItem]) -> dict[str, CloudItem]:
        """Return new folders whose parent is in the tree, including new nested folders."""
        candidates = [
            item
            for item in items
            if item.is_folder and not item.removed and item.id not in state.folders
        ]
        added: dict[str, CloudItem] = {}
        grew = True
        while grew:
            grew = False
            for item in candidates:
                parent_known = item.parent_id in state.folders or item.parent_id in added
                if item.id not in added and parent_known:
                    added[item.id] = item
                    grew = True
        return added

    @staticmethod
    def _leaves_tree(state: _Pass, item: CloudItem, tree: set[str]) -> bool:
        """Tell whether a known folder was removed or moved out of the tree."""
        if item.id not in state.folders or item.id == state.root.id:
            return False
        return item.removed or item.parent_id not in tree

    async def _walk(self, state: _Pass, start: Sequence[str]) -> None:
        """List folders breadth first, storing files and the folders found below them."""
        queue = deque(start)
        while queue:
            folder_id = queue.popleft()
            files: list[CloudItem] = []
            folders: list[tuple[str, str | None]] = []
            async for item in state.drive.children(folder_id):
                if item.is_folder:
                    if item.id not in state.folders and item.id not in queue:
                        folders.append((item.id, folder_id))
                        queue.append(item.id)
                elif media_type_for(item.name):
                    files.append(item)
                if len(files) + len(folders) >= BATCH_SIZE:
                    await self._store(state, files, folders)
                    files, folders = [], []
                    await state.lease.beat()
            await self._store(state, files, folders)

    async def _store(
        self,
        state: _Pass,
        files: Sequence[CloudItem],
        folders: Sequence[tuple[str, str | None]],
    ) -> None:
        """Record folders and upsert files; a new content version queues indexing."""
        state.folders.update(folder_id for folder_id, _ in folders)
        principals = (
            {item.id: await state.drive.principals(item.id) for item in files}
            if state.upstream
            else {}
        )
        async with self._session_factory() as db, db.begin():
            await set_worker_context(db, state.tenant_id)
            if folders:
                statement = insert(SourceFolder).values(
                    [
                        {
                            "tenant_id": state.tenant_id,
                            "source_id": state.source_id,
                            "folder_id": folder_id,
                            "parent_id": parent_id,
                        }
                        for folder_id, parent_id in folders
                    ]
                )
                await db.execute(
                    statement.on_conflict_do_update(
                        index_elements=[
                            SourceFolder.tenant_id,
                            SourceFolder.source_id,
                            SourceFolder.folder_id,
                        ],
                        set_={"parent_id": statement.excluded.parent_id},
                    )
                )
            if not files:
                return
            rows = await self._upsert(db, state, files)
            for asset_id, _, version, status, _ in rows:
                if status == AssetStatus.PENDING:
                    await self._jobs.enqueue(db, index_job(state.tenant_id, asset_id, version))
            if state.upstream:
                await self._replace_principals(db, state, rows, principals)
            added = sum(1 for *_, inserted in rows if inserted)
            pending = sum(1 for row in rows if row[3] == AssetStatus.PENDING)
            await self._count(
                db, state, seen=len(rows), added=added, updated=max(pending - added, 0)
            )

    async def _upsert(
        self, db: AsyncSession, state: _Pass, files: Sequence[CloudItem]
    ) -> Sequence[StoredRow]:
        """Insert new files and update known ones; only a content change resets indexing."""
        statement = insert(Asset).values(
            [
                {
                    "id": uuid7(),
                    "tenant_id": state.tenant_id,
                    "source_id": state.source_id,
                    "external_id": item.id,
                    "version": item.version,
                    "name": item.name,
                    "media_type": media_type_for(item.name),
                    "size": item.size,
                    "modified_at": item.modified_at,
                    "status": AssetStatus.PENDING,
                }
                for item in files
            ]
        )
        excluded = statement.excluded
        changed = (Asset.version != excluded.version) | (Asset.status == AssetStatus.MISSING)
        upsert = statement.on_conflict_do_update(
            index_elements=[Asset.tenant_id, Asset.source_id, Asset.external_id],
            set_={
                "name": excluded.name,
                "media_type": excluded.media_type,
                "size": excluded.size,
                "modified_at": excluded.modified_at,
                "version": excluded.version,
                "sha256": case((changed, null()), else_=Asset.sha256),
                "status": case((changed, AssetStatus.PENDING.value), else_=Asset.status),
                "error_code": case((changed, null()), else_=Asset.error_code),
                "last_seen_at": func.now(),
            },
        )
        result = await db.execute(
            upsert.returning(
                Asset.id,
                Asset.external_id,
                Asset.version,
                Asset.status,
                literal_column("xmax = 0", Boolean),
            )
        )
        return result.all()

    @staticmethod
    async def _replace_principals(
        db: AsyncSession,
        state: _Pass,
        rows: Sequence[StoredRow],
        principals: dict[str, list[str]],
    ) -> None:
        """Replace the upstream readers of stored files."""
        await db.execute(
            delete(AssetPrincipal).where(
                AssetPrincipal.tenant_id == state.tenant_id,
                AssetPrincipal.asset_id.in_([row[0] for row in rows]),
            )
        )
        db.add_all(
            AssetPrincipal(tenant_id=state.tenant_id, asset_id=asset_id, principal=principal)
            for asset_id, external_id, *_ in rows
            for principal in principals.get(external_id, [])
        )

    async def _mark_missing(self, state: _Pass, external_ids: Sequence[str]) -> None:
        """Mark removed, trashed, moved-out and unreadable files as missing."""
        if not external_ids:
            return
        async with self._session_factory() as db, db.begin():
            await set_worker_context(db, state.tenant_id)
            missing = await db.execute(
                update(Asset)
                .where(
                    Asset.tenant_id == state.tenant_id,
                    Asset.source_id == state.source_id,
                    Asset.external_id.in_(external_ids),
                    Asset.status.not_in(GONE),
                )
                .values(status=AssetStatus.MISSING)
                .returning(Asset.id)
            )
            await self._count(db, state, missing=len(missing.all()))

    async def _save_cursor(self, state: _Pass, cursor: str) -> None:
        """Store the position reached in the change feed."""
        async with self._session_factory() as db, db.begin():
            await set_worker_context(db, state.tenant_id)
            await db.execute(
                update(Source).where(Source.id == state.source_id).values(sync_cursor=cursor)
            )

    @staticmethod
    async def _count(db: AsyncSession, state: _Pass, **counts: int) -> None:
        """Add to the counters of the current run."""
        await db.execute(
            update(SyncRun)
            .where(SyncRun.id == state.run_id)
            .values({name: getattr(SyncRun, name) + value for name, value in counts.items()})
        )
