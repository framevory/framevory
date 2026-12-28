import os
from collections.abc import Mapping
from pathlib import Path
from typing import Literal
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, ValidationError

from framevory.updates.models import UpdateRun, UpdateState, UpdateStep, UpdateTrigger
from framevory.updates.versions import MAX_VERSION_LENGTH

FOLDER_VARIABLE = "FRAMEVORY_UPDATE_FOLDER"
BUTTON_VARIABLE = "FRAMEVORY_UPDATE_BUTTON"
DEFAULT_FOLDER = "/run/framevory/update"
MAX_STATUS_BYTES = 4096


def button_available(environment: Mapping[str, str] = os.environ) -> bool:
    """Tell whether the server has the service that installs updates."""
    return environment.get(BUTTON_VARIABLE) == "on"


class HostStatus(BaseModel):
    """What the service of the server reports about its last update."""

    model_config = ConfigDict(frozen=True)

    id: UUID
    trigger: UpdateTrigger
    from_version: str = Field(alias="from", max_length=MAX_VERSION_LENGTH)
    to_version: str = Field(alias="to", max_length=MAX_VERSION_LENGTH)
    state: Literal[UpdateState.RUNNING, UpdateState.SUCCEEDED, UpdateState.FAILED]
    step: UpdateStep
    started_at: AwareDatetime
    updated_at: AwareDatetime


class HostFolder:
    """The folder that the scheduler shares with the update service of the server."""

    def __init__(self, path: Path) -> None:
        self._requests = path / "in"
        self._status = path / "out" / "status.json"

    @classmethod
    def from_env(cls, environment: Mapping[str, str] = os.environ) -> "HostFolder":
        """Use the mounted folder, or the one that a test names."""
        return cls(Path(environment.get(FOLDER_VARIABLE, DEFAULT_FOLDER)))

    @property
    def available(self) -> bool:
        """Tell whether the server shares the folder."""
        return self._requests.is_dir()

    def status(self) -> HostStatus | None:
        """Return the last status, or None when there is none that can be read."""
        try:
            with self._status.open("rb") as stream:
                return HostStatus.model_validate_json(stream.read(MAX_STATUS_BYTES))
        except (OSError, ValidationError):
            return None

    def send(self, run: UpdateRun) -> None:
        """Ask the server for an update; the file appears in one step."""
        part = self._requests / "request.part"
        part.write_text(f"{run.to_version} {run.trigger} {run.id}", encoding="ascii")
        part.replace(self._requests / "request")
