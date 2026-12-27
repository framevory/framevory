import re
from pathlib import PurePosixPath
from typing import Annotated, Literal, Self

from pydantic import (
    AnyHttpUrl,
    Field,
    SecretStr,
    StringConstraints,
    field_validator,
    model_validator,
)

from framevory.ai.registry import PROVIDERS, AiTask, ProviderName
from framevory.config.schema import (
    DEFAULT_ENTRA_TENANT,
    BucketName,
    CronExpression,
    EntraTenant,
    Slug,
    StrictModel,
)
from framevory.install.schedule import on_calendar

Bind = Annotated[str, StringConstraints(pattern=r"^((\d{1,3}\.){3}\d{1,3}:)?\d{1,5}$")]
FORBIDDEN_FOLDERS = (
    "/bin",
    "/boot",
    "/dev",
    "/etc",
    "/lib",
    "/opt/framevory",
    "/proc",
    "/root",
    "/run",
    "/sbin",
    "/sys",
    "/usr",
    "/var/lib/docker",
)
MODEL_TASKS = (AiTask.VISION, AiTask.EMBEDDING, AiTask.ASSISTANT, AiTask.TRANSCRIPTION)


def slug_of(name: str) -> str:
    """Make an organization or folder id from a display name."""
    slug = re.sub(r"[^a-z0-9]+", "-", name.strip().lower()).strip("-")[:63].strip("-")
    return slug or "main"


def _inside(path: str, folder: str) -> bool:
    """Return whether a normalized absolute path is a folder or inside it."""
    return path == folder or path.startswith(folder + "/")


class NetworkAnswers(StrictModel):
    """Host ports and the address that Caddy serves."""

    http_bind: Bind = "80"
    https_bind: Bind = "443"
    site_address: str | None = Field(default=None, max_length=255, pattern=r"^[A-Za-z0-9.:\-]+$")


class StorageAnswers(StrictModel):
    """Bundled RustFS or an external S3-compatible bucket for managed media."""

    type: Literal["bundled", "s3"] = "bundled"
    endpoint: AnyHttpUrl | None = None
    region: str = Field(default="us-east-1", min_length=1, max_length=64)
    bucket: BucketName = "framevory-media"
    path_style: bool = True
    access_key: SecretStr | None = None
    secret_key: SecretStr | None = None

    @model_validator(mode="after")
    def check_external(self) -> Self:
        """Require an endpoint for an external bucket."""
        if self.type == "s3" and self.endpoint is None:
            raise ValueError("endpoint is required for external S3 storage")
        return self


class LocalFolderAnswers(StrictModel):
    """A host folder that Framevory indexes read-only."""

    id: Slug
    name: str = Field(min_length=1, max_length=100)
    host_path: str = Field(min_length=2, max_length=4096)
    organizations: tuple[Slug, ...] = ()

    @field_validator("host_path")
    @classmethod
    def check_host_path(cls, value: str) -> str:
        """Accept an absolute folder outside system and Framevory folders."""
        if not value.startswith("/") or "\x00" in value:
            raise ValueError("host_path must be an absolute path")
        path = str(PurePosixPath(value))
        if ".." in PurePosixPath(value).parts or path == "/":
            raise ValueError("host_path must be a folder below /")
        if any(_inside(path, folder) for folder in FORBIDDEN_FOLDERS):
            raise ValueError("host_path must not be a system or Framevory folder")
        return path


class AiModels(StrictModel):
    """The model of each task; an empty task stays without AI."""

    vision: str | None = Field(default=None, min_length=1, max_length=200)
    embedding: str | None = Field(default=None, min_length=1, max_length=200)
    embedding_dimensions: int | None = Field(default=None, ge=8, le=8192)
    embedding_profile: Slug | None = None
    assistant: str | None = Field(default=None, min_length=1, max_length=200)
    transcription: str | None = Field(default=None, min_length=1, max_length=200)

    def of(self, task: AiTask) -> str | None:
        """Return the model of a task."""
        value: str | None = getattr(self, task.value)
        return value


class ProviderAnswers(StrictModel):
    """An AI provider with its address and its key; without a key the stored one stays."""

    provider: ProviderName
    base_url: AnyHttpUrl | None = None
    api_key: SecretStr | None = None

    @model_validator(mode="after")
    def check_address(self) -> Self:
        """Require an address for a provider that has no fixed one."""
        if PROVIDERS[self.provider].default_base_url is None and self.base_url is None:
            raise ValueError(f"base_url is required for provider {self.provider}")
        return self


class SearchAnswers(ProviderAnswers):
    """A second provider that serves only search by meaning."""

    model: str = Field(min_length=1, max_length=200)
    dimensions: int = Field(ge=8, le=8192)
    profile: Slug | None = None

    @model_validator(mode="after")
    def check_task(self) -> Self:
        """Accept only a provider with embedding models."""
        if AiTask.EMBEDDING not in PROVIDERS[self.provider].tasks:
            raise ValueError(f"provider {self.provider} does not support embedding")
        return self


class AiAnswers(StrictModel):
    """One provider for the AI tasks and an optional one for search, no AI, or the current AI."""

    keep: bool = False
    provider: ProviderName | None = None
    base_url: AnyHttpUrl | None = None
    api_key: SecretStr | None = None
    models: AiModels = Field(default_factory=AiModels)
    search: SearchAnswers | None = None

    @model_validator(mode="after")
    def check_models(self) -> Self:
        """Ask for models the provider supports and for the embedding size."""
        if self.keep and (self.provider is not None or self.api_key is not None):
            raise ValueError("keep the current AI settings or choose a provider, not both")
        if self.provider is None:
            if self.search or any(self.models.of(task) for task in MODEL_TASKS):
                raise ValueError("choose a provider for the models")
            return self
        if self.search and self.models.embedding:
            raise ValueError("choose one embedding model")
        info = PROVIDERS[self.provider]
        if info.default_base_url is None and self.base_url is None:
            raise ValueError(f"base_url is required for provider {self.provider}")
        chosen = [task for task in MODEL_TASKS if self.models.of(task)]
        if not chosen:
            raise ValueError("choose a model for at least one task")
        for task in chosen:
            if task not in info.tasks:
                raise ValueError(f"provider {self.provider} does not support {task}")
        if self.models.embedding and self.models.embedding_dimensions is None:
            raise ValueError("embedding_dimensions is required with an embedding model")
        return self


class ConnectorAppAnswers(StrictModel):
    """The OAuth app of a cloud provider; without a secret the stored one stays."""

    client_id: str = Field(min_length=1, max_length=255)
    client_secret: SecretStr | None = None


class MicrosoftAppAnswers(ConnectorAppAnswers):
    """The Microsoft Entra app and the tenant whose accounts may sign in."""

    tenant: EntraTenant = DEFAULT_ENTRA_TENANT


class ConnectorAnswers(StrictModel):
    """The apps that connect Google Drive and Microsoft 365; an empty provider has no app."""

    google_drive: ConnectorAppAnswers | None = None
    microsoft: MicrosoftAppAnswers | None = None


class BackupAnswers(StrictModel):
    """Scheduled restic backups to a host folder or a remote repository; none keeps the stored."""

    enabled: bool = False
    schedule: CronExpression = "0 3 * * *"
    retention_days: int = Field(default=14, ge=1, le=3650)
    repository: str | None = Field(default=None, min_length=2, max_length=1024)
    s3_access_key: SecretStr | None = None
    s3_secret_key: SecretStr | None = None

    @field_validator("schedule")
    @classmethod
    def check_schedule(cls, value: str) -> str:
        """Accept only schedules that a systemd timer can express."""
        on_calendar(value)
        return value

    @field_validator("repository")
    @classmethod
    def check_repository(cls, value: str | None) -> str | None:
        """Accept an absolute host folder or an s3: or rest: repository address."""
        if value is None:
            return None
        if value.startswith(("s3:", "rest:")):
            return value
        if not value.startswith("/") or ".." in PurePosixPath(value).parts:
            raise ValueError("repository must be an absolute folder or an s3: or rest: address")
        path = str(PurePosixPath(value))
        if any(_inside(path, folder) for folder in FORBIDDEN_FOLDERS if folder != "/opt/framevory"):
            raise ValueError("repository must not be a system folder")
        return path

    @property
    def is_folder(self) -> bool:
        """Return whether the repository is a folder on this server."""
        return self.repository is not None and self.repository.startswith("/")


class AdminAnswers(StrictModel):
    """The first instance admin and organization; the password is asked separately."""

    email: str = Field(min_length=3, max_length=320, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
    name: str = Field(min_length=1, max_length=200)
    organization: str = Field(min_length=1, max_length=200)
    password_file: str | None = Field(default=None, pattern=r"^/", max_length=4096)

    @property
    def slug(self) -> str:
        """Return the slug of the first organization."""
        return slug_of(self.organization)


class InstallAnswers(StrictModel):
    """Everything the installer asks, in every mode; without connectors the current apps stay."""

    instance_name: str = Field(default="Framevory", min_length=1, max_length=100)
    public_url: AnyHttpUrl
    network: NetworkAnswers = Field(default_factory=NetworkAnswers)
    storage: StorageAnswers = Field(default_factory=StorageAnswers)
    local_folders: tuple[LocalFolderAnswers, ...] = ()
    ai: AiAnswers = Field(default_factory=AiAnswers)
    connectors: ConnectorAnswers | None = None
    worker_concurrency: int = Field(default=2, ge=1, le=32)
    backup: BackupAnswers = Field(default_factory=BackupAnswers)
    admin: AdminAnswers | None = None

    @model_validator(mode="after")
    def check_folders(self) -> Self:
        """Keep folder ids and host paths unique."""
        ids = [folder.id for folder in self.local_folders]
        paths = [folder.host_path for folder in self.local_folders]
        if len(ids) != len(set(ids)) or len(paths) != len(set(paths)):
            raise ValueError("local folder ids and host paths must be unique")
        return self

    @property
    def site_address(self) -> str:
        """Return the Caddy site address: the domain for HTTPS, else plain HTTP on port 80."""
        if self.network.site_address:
            return self.network.site_address
        if self.public_url.scheme == "https" and self.public_url.host:
            return self.public_url.host
        return ":80"
