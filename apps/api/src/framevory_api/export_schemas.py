from datetime import datetime
from typing import Literal
from uuid import UUID

from framevory_api.schemas import ApiModel

type ExportState = Literal["pending", "running", "ready", "failed", "expired"]


class ExportOut(ApiModel):
    """An organization export; a ready export can be downloaded until it expires."""

    id: UUID
    status: ExportState
    size: int | None
    asset_count: int | None
    file_count: int | None
    error_code: str | None
    created_at: datetime
    finished_at: datetime | None
    expires_at: datetime | None
