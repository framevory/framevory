from enum import StrEnum
from typing import Annotated, Literal, Self

from pydantic import AnyHttpUrl, BaseModel, ConfigDict, Field, StringConstraints, model_validator

SCHEMA_VERSION = 1

SecretRef = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]{0,63}$")]
Slug = Annotated[str, StringConstraints(pattern=r"^[a-z0-9][a-z0-9-]{0,62}$")]
BucketName = Annotated[str, StringConstraints(pattern=r"^[a-z0-9][a-z0-9.-]{1,61}[a-z0-9]$")]
CronExpression = Annotated[str, StringConstraints(pattern=r"^\S+( \S+){4}$")]
Identifier = Annotated[str, StringConstraints(pattern=r"^[a-z_][a-z0-9_]{0,62}$")]


class StrictModel(BaseModel):
    """Immutable model that rejects unknown keys and validates defaults."""

    model_config = ConfigDict(extra="forbid", frozen=True, validate_default=True)


class Registration(StrEnum):
    """Who can create an account."""

    INVITATION = "invitation"
    OPEN = "open"


class InstanceConfig(StrictModel):
    """General instance settings."""

    name: str = Field(default="Framevory", min_length=1, max_length=100)
    public_url: AnyHttpUrl
    telemetry: bool = False
    registration: Registration = Registration.INVITATION


class DatabaseConfig(StrictModel):
    """PostgreSQL connection settings for the application and migration roles."""

    host: str = "postgres"
    port: int = Field(default=5432, ge=1, le=65535)
    name: Identifier = "framevory"
    user: Identifier = "framevory_app"
    password_ref: SecretRef = "db_app_password"
    owner_user: Identifier = "framevory_owner"
    owner_password_ref: SecretRef = "db_owner_password"


class RedisConfig(StrictModel):
    """Redis broker settings."""

    host: str = "redis"
    port: int = Field(default=6379, ge=1, le=65535)
    db: int = Field(default=0, ge=0, le=15)
    password_ref: SecretRef | None = "redis_password"


class S3StorageConfig(StrictModel):
    """S3-compatible managed storage."""

    type: Literal["s3"] = "s3"
    endpoint: AnyHttpUrl = AnyHttpUrl("http://rustfs:9000")
    public_endpoint: AnyHttpUrl | None = None
    region: str = "us-east-1"
    bucket: BucketName = "framevory-media"
    path_style: bool = True
    access_key_ref: SecretRef = "storage_access_key"
    secret_key_ref: SecretRef = "storage_secret_key"


class LocalRootConfig(StrictModel):
    """A read-only server folder that the listed organizations can index."""

    id: Slug
    display_name: str = Field(min_length=1, max_length=100)
    path: str = Field(pattern=r"^/", max_length=4096)
    organizations: tuple[Slug, ...] = ()


class StorageConfig(StrictModel):
    """Managed storage, local folders and upload limits."""

    managed: S3StorageConfig = Field(default_factory=S3StorageConfig)
    local_roots: tuple[LocalRootConfig, ...] = ()
    allow_private_endpoints: bool = False
    max_upload_bytes: int = Field(default=50 * 1024**3, ge=1)
    upload_ttl_hours: int = Field(default=24, ge=1, le=720)
    deleted_retention_days: int = Field(default=30, ge=0, le=3650)

    @model_validator(mode="after")
    def check_unique_roots(self) -> Self:
        """Keep local root ids unique because sources refer to them."""
        ids = [root.id for root in self.local_roots]
        if len(ids) != len(set(ids)):
            raise ValueError("local root ids must be unique")
        return self


class AiMode(StrEnum):
    """Where AI inference runs."""

    EXTERNAL = "external"
    HYBRID = "hybrid"
    LOCAL = "local"


class ProviderName(StrEnum):
    """Supported AI provider adapters."""

    OPENAI = "openai"
    GEMINI = "gemini"
    ANTHROPIC = "anthropic"
    OLLAMA = "ollama"
    VLLM = "vllm"


class AiTaskConfig(StrictModel):
    """Provider and model for one AI task."""

    provider: ProviderName
    model: str = Field(min_length=1, max_length=200)
    base_url: AnyHttpUrl | None = None
    secret_ref: SecretRef | None = None


class EmbeddingTaskConfig(AiTaskConfig):
    """Embedding task with its compatibility profile."""

    profile: Slug


class AiTasksConfig(StrictModel):
    """Instance default provider per AI task."""

    vision: AiTaskConfig | None = None
    embedding: EmbeddingTaskConfig | None = None
    assistant: AiTaskConfig | None = None
    transcription: AiTaskConfig | None = None


class AiConfig(StrictModel):
    """AI gateway defaults."""

    mode: AiMode = AiMode.EXTERNAL
    tasks: AiTasksConfig = Field(default_factory=AiTasksConfig)
    allow_org_overrides: bool = False


class BackupConfig(StrictModel):
    """Scheduled backup settings."""

    enabled: bool = False
    schedule: CronExpression = "0 3 * * *"
    destination_ref: SecretRef | None = None
    retention_days: int = Field(default=14, ge=1, le=3650)

    @model_validator(mode="after")
    def require_destination(self) -> Self:
        """Require a destination when backups are enabled."""
        if self.enabled and self.destination_ref is None:
            raise ValueError("destination_ref is required when backups are enabled")
        return self


class SecurityConfig(StrictModel):
    """Key material references, session lifetimes and login protection."""

    secret_key_ref: SecretRef = "instance_secret_key"
    session_idle_hours: int = Field(default=168, ge=1, le=8760)
    session_absolute_hours: int = Field(default=720, ge=1, le=8760)
    invitation_ttl_hours: int = Field(default=168, ge=1, le=2160)
    password_reset_ttl_minutes: int = Field(default=60, ge=5, le=1440)
    min_password_length: int = Field(default=12, ge=8, le=128)
    login_failures_per_account: int = Field(default=10, ge=1, le=1000)
    login_failures_per_ip: int = Field(default=50, ge=1, le=10000)
    login_window_minutes: int = Field(default=15, ge=1, le=1440)

    @model_validator(mode="after")
    def check_session_lifetimes(self) -> Self:
        """Keep the idle timeout within the absolute session lifetime."""
        if self.session_idle_hours > self.session_absolute_hours:
            raise ValueError("session_idle_hours cannot exceed session_absolute_hours")
        return self


class OidcProviderConfig(StrictModel):
    """An OpenID Connect provider for sign-in; identities map by issuer and subject."""

    id: Slug
    display_name: str = Field(min_length=1, max_length=100)
    issuer: AnyHttpUrl
    client_id: str = Field(min_length=1, max_length=255)
    client_secret_ref: SecretRef | None = None
    scopes: tuple[str, ...] = ("openid", "email", "profile")
    allow_insecure_http: bool = False

    @model_validator(mode="after")
    def check_provider(self) -> Self:
        """Require the openid scope and HTTPS unless HTTP is allowed explicitly."""
        if "openid" not in self.scopes:
            raise ValueError("scopes must include openid")
        if self.issuer.scheme != "https" and not self.allow_insecure_http:
            raise ValueError("issuer must use https unless allow_insecure_http is true")
        return self


class AuthConfig(StrictModel):
    """External sign-in providers."""

    oidc: tuple[OidcProviderConfig, ...] = ()

    @model_validator(mode="after")
    def check_unique_ids(self) -> Self:
        """Keep provider ids unique because they appear in URLs."""
        ids = [provider.id for provider in self.oidc]
        if len(ids) != len(set(ids)):
            raise ValueError("oidc provider ids must be unique")
        return self


class FramevoryConfig(StrictModel):
    """Complete instance configuration, schema version 1."""

    schema_version: Literal[1]
    instance: InstanceConfig
    database: DatabaseConfig = Field(default_factory=DatabaseConfig)
    redis: RedisConfig = Field(default_factory=RedisConfig)
    storage: StorageConfig = Field(default_factory=StorageConfig)
    ai: AiConfig = Field(default_factory=AiConfig)
    backup: BackupConfig = Field(default_factory=BackupConfig)
    security: SecurityConfig = Field(default_factory=SecurityConfig)
    auth: AuthConfig = Field(default_factory=AuthConfig)
