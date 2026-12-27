from datetime import datetime
from uuid import UUID

from pydantic import Field

from framevory.updates.models import UpdateState, UpdateStep, UpdateTrigger
from framevory.updates.versions import MAX_VERSION_LENGTH
from framevory_api.schemas import ApiModel


class UpdateRunOut(ApiModel):
    """One update; the step is the one that runs, or the one that failed."""

    id: UUID
    trigger: UpdateTrigger
    from_version: str
    to_version: str
    state: UpdateState
    step: UpdateStep
    started_by: str | None
    created_at: datetime
    finished_at: datetime | None


class NewVersionOut(ApiModel):
    """The newest version that this server can install."""

    version: str
    highlights: list[str]
    page_url: str | None
    published_at: datetime | None


class UpdatesOut(ApiModel):
    """New versions, the update settings and the last updates of this server."""

    current_version: str
    button: bool
    check_locked: bool
    check: bool
    automatic: bool
    hour: int
    time_zone: str
    checked_at: datetime | None
    check_failed: bool
    needs_password: bool
    available: NewVersionOut | None
    active: UpdateRunOut | None
    failure: UpdateRunOut | None
    history: list[UpdateRunOut]


class UpdateSettingsIn(ApiModel):
    """Whether the server looks for new versions, and when it installs them."""

    check: bool
    automatic: bool
    hour: int = Field(ge=0, le=23)
    time_zone: str = Field(min_length=1, max_length=64)


class UpdateStartIn(ApiModel):
    """The version that the admin confirms, with the password of the admin."""

    version: str = Field(min_length=1, max_length=MAX_VERSION_LENGTH)
    password: str = Field(default="", max_length=1024)
