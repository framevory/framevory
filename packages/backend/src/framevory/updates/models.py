from datetime import datetime
from enum import StrEnum
from uuid import UUID

from sqlalchemy import CheckConstraint, ForeignKey, Index, String, Text, func
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import Mapped, mapped_column

from framevory.common.clock import utcnow
from framevory.common.ids import uuid7
from framevory.db.base import Base


class UpdateTrigger(StrEnum):
    """What started an update."""

    BUTTON = "button"
    AUTOMATIC = "automatic"
    COMMAND = "command"


class UpdateState(StrEnum):
    """How far an update is."""

    REQUESTED = "requested"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"


ACTIVE_STATES = (UpdateState.REQUESTED, UpdateState.RUNNING)


class UpdateStep(StrEnum):
    """The step that runs, or the step that failed."""

    REQUEST = "request"
    FETCH = "fetch"
    VERIFY = "verify"
    IMAGES = "images"
    BACKUP = "backup"
    START = "start"
    RETURN = "return"
    INTERRUPTED = "interrupted"
    DONE = "done"


class StoredUpdateSettings(Base):
    """How the instance looks for new versions and installs them; one row at most."""

    __tablename__ = "update_settings"
    __table_args__ = (
        CheckConstraint("id = 1", name="single_row"),
        CheckConstraint("hour BETWEEN 0 AND 23", name="hour"),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=False)
    check_enabled: Mapped[bool]
    automatic: Mapped[bool]
    hour: Mapped[int]
    time_zone: Mapped[str] = mapped_column(String(64))
    updated_by: Mapped[UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    updated_at: Mapped[datetime] = mapped_column(
        default=utcnow, server_default=func.now(), onupdate=utcnow
    )


class LatestRelease(Base):
    """What the last check found; version is empty when no newer release exists."""

    __tablename__ = "update_release"
    __table_args__ = (CheckConstraint("id = 1", name="single_row"),)

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=False)
    checked_at: Mapped[datetime]
    error_code: Mapped[str | None] = mapped_column(String(64))
    version: Mapped[str | None] = mapped_column(String(64))
    highlights: Mapped[list[str]] = mapped_column(ARRAY(Text), default=list, server_default="{}")
    page_url: Mapped[str | None] = mapped_column(String(500))
    published_at: Mapped[datetime | None]


class UpdateRun(Base):
    """One update of the instance, from the request to the result."""

    __tablename__ = "update_runs"
    __table_args__ = (
        CheckConstraint("trigger IN ('button', 'automatic', 'command')", name="trigger"),
        CheckConstraint("state IN ('requested', 'running', 'succeeded', 'failed')", name="state"),
        Index("ix_update_runs_created_at", "created_at"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid7)
    trigger: Mapped[str] = mapped_column(String(16))
    from_version: Mapped[str] = mapped_column(String(64))
    to_version: Mapped[str] = mapped_column(String(64))
    state: Mapped[str] = mapped_column(String(16), default=UpdateState.REQUESTED)
    step: Mapped[str] = mapped_column(String(16), default=UpdateStep.REQUEST)
    started_by: Mapped[UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(default=utcnow, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(default=utcnow, server_default=func.now())
    finished_at: Mapped[datetime | None]
