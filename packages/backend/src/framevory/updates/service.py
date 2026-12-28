from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from framevory import __version__
from framevory.audit.models import AuditResult
from framevory.audit.service import AuditEntry, AuditLog
from framevory.auth.models import User
from framevory.common.clock import utcnow
from framevory.common.errors import ConflictError, InvalidInputError
from framevory.updates.models import (
    LatestRelease,
    StoredUpdateSettings,
    UpdateRun,
    UpdateState,
    UpdateTrigger,
)
from framevory.updates.runs import active_run, lock_runs, stopping_failure, timed_out
from framevory.updates.settings import (
    SINGLE_ROW,
    UpdateSettings,
    UpdateSettingsLoader,
    is_time_zone,
)
from framevory.updates.versions import is_newer

HISTORY_ITEMS = 20


@dataclass(frozen=True)
class RunView:
    """One update with the name of the admin who started it."""

    run: UpdateRun
    started_by: str | None


@dataclass(frozen=True)
class UpdatesView:
    """Everything that the update page shows."""

    current: str
    button: bool
    locked: bool
    settings: UpdateSettings
    checked_at: datetime | None
    check_failed: bool
    available: LatestRelease | None
    active: RunView | None
    failure: RunView | None
    history: Sequence[RunView]


class UpdateService:
    """Show new versions to instance admins, keep the settings and start an update."""

    def __init__(
        self,
        settings: UpdateSettingsLoader,
        audit: AuditLog,
        *,
        button: bool,
        version: str = __version__,
        clock: Callable[[], datetime] = utcnow,
    ) -> None:
        self._settings = settings
        self._audit = audit
        self._button = button
        self._version = version
        self._clock = clock

    async def view(self, db: AsyncSession) -> UpdatesView:
        """Describe the newest version, the settings and the last updates."""
        now = self._clock()
        settings = await self._settings.read(db)
        known = await db.get(LatestRelease, SINGLE_ROW)
        rows = (
            await db.execute(
                select(UpdateRun, User.display_name)
                .outerjoin(User, User.id == UpdateRun.started_by)
                .order_by(UpdateRun.created_at.desc())
                .limit(HISTORY_ITEMS)
            )
        ).all()
        history = [RunView(run, name) for run, name in rows]
        failure = await stopping_failure(db, self._version)
        return UpdatesView(
            current=self._version,
            button=self._button,
            locked=self._settings.locked,
            settings=settings,
            checked_at=known.checked_at if known else None,
            check_failed=known is not None and known.error_code is not None,
            available=self._available(settings, known),
            active=next((item for item in history if self._is_active(item.run, now)), None),
            failure=RunView(failure, None) if failure else None,
            history=history,
        )

    async def set(self, db: AsyncSession, actor_id: UUID, settings: UpdateSettings) -> None:
        """Store the settings; automatic updates need the check and the service."""
        if settings.check and self._settings.locked:
            raise ConflictError("The configuration file turns the check off", code="check_locked")
        if settings.automatic and not settings.check:
            raise ConflictError("Automatic updates need the check", code="check_needed")
        if settings.automatic and not self._button:
            raise ConflictError("The server has no update service", code="update_button_off")
        if not is_time_zone(settings.time_zone):
            raise InvalidInputError("The time zone is not known", code="unknown_time_zone")
        stored = await db.get(StoredUpdateSettings, SINGLE_ROW)
        if stored is None:
            stored = StoredUpdateSettings(id=SINGLE_ROW)
            db.add(stored)
        stored.check_enabled = settings.check
        stored.automatic = settings.automatic
        stored.hour = settings.hour
        stored.time_zone = settings.time_zone
        stored.updated_by = actor_id
        await db.flush()
        await self._record(
            db,
            actor_id,
            "updates.settings.set",
            "update_settings",
            "instance",
            check="on" if settings.check else "off",
            automatic="on" if settings.automatic else "off",
            hour=str(settings.hour),
            time_zone=settings.time_zone,
        )

    async def start(self, db: AsyncSession, actor_id: UUID, version: str) -> UpdateRun:
        """Request the version that the admin confirmed; the scheduler passes it to the server."""
        if not self._button:
            raise ConflictError("The server has no update service", code="update_button_off")
        await lock_runs(db)
        now = self._clock()
        if await active_run(db, now):
            raise ConflictError("An update runs already", code="update_running")
        available = self._available(
            await self._settings.read(db), await db.get(LatestRelease, SINGLE_ROW)
        )
        if available is None or available.version != version:
            raise ConflictError("The newest version changed", code="update_version_changed")
        run = UpdateRun(
            trigger=UpdateTrigger.BUTTON,
            from_version=self._version,
            to_version=version,
            started_by=actor_id,
            created_at=now,
            updated_at=now,
        )
        db.add(run)
        await db.flush()
        await self._record(
            db,
            actor_id,
            "updates.start",
            "update",
            str(run.id),
            **{"from": run.from_version, "to": run.to_version},
        )
        return run

    def _available(
        self, settings: UpdateSettings, known: LatestRelease | None
    ) -> LatestRelease | None:
        """Return the known release when the check is on and the release is newer."""
        if not settings.check or known is None or not known.version:
            return None
        return known if is_newer(known.version, self._version) else None

    def _is_active(self, run: UpdateRun, now: datetime) -> bool:
        """Tell whether an update still waits or runs."""
        active = run.state in (UpdateState.REQUESTED, UpdateState.RUNNING)
        return active and timed_out(run, now) is None

    async def _record(
        self,
        db: AsyncSession,
        actor_id: UUID,
        action: str,
        target_type: str,
        target_id: str,
        **details: str,
    ) -> None:
        """Audit a change or a start."""
        await self._audit.record(
            db,
            AuditEntry(
                action=action,
                result=AuditResult.SUCCESS,
                actor_user_id=actor_id,
                target_type=target_type,
                target_id=target_id,
                details=details,
            ),
        )
