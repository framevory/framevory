from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from framevory.common.errors import DomainError


class MediaError(DomainError):
    """A media file that cannot be decoded; a retry gives the same result."""

    code = "media_corrupt"


class Frozen(BaseModel):
    """Immutable message that rejects unknown keys."""

    model_config = ConfigDict(extra="forbid", frozen=True)


class DecodeLimits(Frozen):
    """Resource limits that the decoder applies to itself before it reads the file."""

    memory_bytes: int = Field(ge=64 * 1024**2)
    cpu_seconds: int = Field(ge=1)
    file_bytes: int = Field(ge=1024**2)


class DecodeRequest(Frozen):
    """What the decoder reads, where it writes and how large the outputs are."""

    input_path: str
    output_dir: str
    media_type: str
    thumbnail_size: int = Field(ge=16)
    preview_size: int = Field(ge=16)
    max_pixels: int = Field(ge=1)
    store_location: bool
    limits: DecodeLimits


class DerivativeFile(Frozen):
    """One generated JPEG in the output folder."""

    file: str
    width: int
    height: int
    size: int


class DecodeResult(Frozen):
    """Metadata of a decoded image and its generated files."""

    status: Literal["ok"] = "ok"
    width: int
    height: int
    orientation: int | None = Field(default=None, ge=1, le=8)
    captured_at: datetime | None = None
    latitude: float | None = Field(default=None, ge=-90, le=90)
    longitude: float | None = Field(default=None, ge=-180, le=180)
    phash: int = Field(ge=-(2**63), lt=2**63)
    thumbnail: DerivativeFile
    preview: DerivativeFile


class DecodeFailure(Frozen):
    """Why the decoder refused a file."""

    status: Literal["failed"] = "failed"
    code: str = Field(pattern=r"^[a-z_]{1,64}$")
    detail: str = Field(max_length=500)


class DecodeReply(Frozen):
    """The single message that the decoder writes to its output."""

    reply: DecodeResult | DecodeFailure = Field(discriminator="status")
