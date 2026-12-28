from decimal import Decimal
from enum import StrEnum
from typing import Annotated, Literal, Self

from pydantic import AnyHttpUrl, BaseModel, ConfigDict, Field, StringConstraints, model_validator

from framevory.ai.registry import (
    PROVIDERS,
    AiMode,
    AiTask,
    ProviderName,
    provider_allowed,
    provider_supports,
)
from framevory.search.methods import MAX_COMPARED_FILES, MIN_COMPARED_FILES, SearchMethod

SCHEMA_VERSION = 1

EntraTenant = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9][A-Za-z0-9.-]{0,99}$")]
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
    source_url: AnyHttpUrl | None = None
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
    sync_interval_minutes: int = Field(default=60, ge=0, le=10_080)
    full_rescan_days: int = Field(default=7, ge=1, le=365)

    @model_validator(mode="after")
    def check_unique_roots(self) -> Self:
        """Keep local root ids unique because sources refer to them."""
        ids = [root.id for root in self.local_roots]
        if len(ids) != len(set(ids)):
            raise ValueError("local root ids must be unique")
        return self


class SandboxConfig(StrictModel):
    """Limits of the child process that decodes one media file."""

    memory_mb: int = Field(default=1536, ge=256, le=65_536)
    cpu_seconds: int = Field(default=120, ge=5, le=3600)
    timeout_seconds: int = Field(default=180, ge=5, le=7200)


class VideoConfig(StrictModel):
    """Scene detection, keyframes, preview video and audio for transcription."""

    max_duration_seconds: int = Field(default=4 * 3600, ge=10, le=24 * 3600)
    analysis_fps: float = Field(default=4.0, gt=0, le=30)
    scene_threshold: float = Field(default=27.0, gt=0, le=255)
    min_scene_seconds: float = Field(default=2.0, ge=0, le=600)
    max_segment_seconds: int = Field(default=60, ge=5, le=3600)
    max_keyframes: int = Field(default=24, ge=1, le=200)
    keyframe_size: int = Field(default=768, ge=128, le=2048)
    proxy: bool = True
    proxy_short_side: int = Field(default=720, ge=144, le=2160)
    proxy_crf: int = Field(default=28, ge=15, le=40)
    proxy_audio_kbps: int = Field(default=96, ge=32, le=320)
    max_proxy_mb: int = Field(default=4096, ge=16, le=65_536)
    transcription_chunk_seconds: int = Field(default=600, ge=60, le=1800)
    silence_dbfs: float = Field(default=-50.0, ge=-100, le=0)
    cpu_seconds_per_minute: int = Field(default=60, ge=1, le=3600)


class MediaConfig(StrictModel):
    """Media decoding, derivatives, metadata privacy and duplicate detection."""

    thumbnail_size: int = Field(default=400, ge=64, le=1024)
    preview_size: int = Field(default=1600, ge=256, le=4096)
    max_pixels: int = Field(default=120_000_000, ge=1_000_000, le=1_000_000_000)
    max_file_bytes: int = Field(default=2 * 1024**3, ge=1024**2)
    temp_dir: str | None = Field(default=None, pattern=r"^/", max_length=4096)
    store_location: bool = False
    description_language: str = Field(default="English", pattern=r"^[A-Za-z][A-Za-z ()-]{1,39}$")
    duplicate_distance: int = Field(default=6, ge=0, le=16)
    sandbox: SandboxConfig = Field(default_factory=SandboxConfig)
    video: VideoConfig = Field(default_factory=VideoConfig)

    @model_validator(mode="after")
    def check_sizes(self) -> Self:
        """Keep thumbnails smaller than previews."""
        if self.thumbnail_size >= self.preview_size:
            raise ValueError("thumbnail_size must be smaller than preview_size")
        return self


class AiPricing(StrictModel):
    """Operator-supplied prices that turn token counts into estimated costs."""

    currency: str = Field(default="EUR", pattern=r"^[A-Z]{3}$")
    input_per_million_tokens: Decimal = Field(ge=0, max_digits=12, decimal_places=6)
    output_per_million_tokens: Decimal = Field(
        default=Decimal(0), ge=0, max_digits=12, decimal_places=6
    )


class AiEndpointConfig(StrictModel):
    """One provider endpoint and model."""

    provider: ProviderName
    model: str = Field(min_length=1, max_length=200)
    base_url: AnyHttpUrl | None = None
    secret_ref: SecretRef | None = None

    @model_validator(mode="after")
    def check_endpoint(self) -> Self:
        """Require a key for hosted providers and an address for self-hosted ones."""
        info = PROVIDERS[self.provider]
        if info.requires_key and self.secret_ref is None:
            raise ValueError(f"secret_ref is required for provider {self.provider}")
        if info.default_base_url is None and self.base_url is None:
            raise ValueError(f"base_url is required for provider {self.provider}")
        return self


class AiTaskConfig(AiEndpointConfig):
    """Provider, limits and optional fallback for one AI task."""

    timeout_seconds: int = Field(default=60, ge=1, le=600)
    max_retries: int = Field(default=2, ge=0, le=5)
    requests_per_minute: int | None = Field(default=None, ge=1, le=100_000)
    max_input_bytes: int = Field(default=20 * 1024**2, ge=1024, le=512 * 1024**2)
    max_output_tokens: int = Field(default=4096, ge=16, le=65_536)
    pricing: AiPricing | None = None
    fallback: AiEndpointConfig | None = None


class EmbeddingTaskConfig(AiTaskConfig):
    """Embedding task with its vector profile; all vectors of a profile share one space."""

    profile: Slug
    dimensions: int = Field(ge=8, le=8192)

    @model_validator(mode="after")
    def check_fallback_model(self) -> Self:
        """Refuse a fallback that would put vectors of another model in the same index."""
        if self.fallback is not None and self.fallback.model != self.model:
            raise ValueError("an embedding fallback must use the same model")
        return self


class AiTasksConfig(StrictModel):
    """Instance default provider per AI task."""

    vision: AiTaskConfig | None = None
    embedding: EmbeddingTaskConfig | None = None
    assistant: AiTaskConfig | None = None
    transcription: AiTaskConfig | None = None

    def get(self, task: AiTask) -> AiTaskConfig | None:
        """Return the configuration of a task, if any."""
        value: AiTaskConfig | None = getattr(self, task.value)
        return value


class AiConfig(StrictModel):
    """AI gateway defaults and what organizations may override."""

    editable: bool = True
    mode: AiMode = AiMode.EXTERNAL
    tasks: AiTasksConfig = Field(default_factory=AiTasksConfig)
    embedding_next: EmbeddingTaskConfig | None = None
    allow_org_overrides: bool = False
    org_providers: tuple[ProviderName, ...] = ()
    org_endpoints: tuple[AnyHttpUrl, ...] = ()

    @model_validator(mode="after")
    def check_policy(self) -> Self:
        """Keep every configured provider, fallback included, inside the mode and task limits."""
        for task in AiTask:
            settings = self.tasks.get(task)
            if settings is None:
                continue
            endpoints = [settings] + ([settings.fallback] if settings.fallback else [])
            for endpoint in endpoints:
                if not provider_allowed(self.mode, endpoint.provider):
                    raise ValueError(
                        f"{task} provider {endpoint.provider} is not allowed in {self.mode} mode"
                    )
                if not provider_supports(endpoint.provider, task):
                    raise ValueError(f"provider {endpoint.provider} does not support {task}")
        for provider in self.org_providers:
            if not provider_allowed(self.mode, provider):
                raise ValueError(f"org provider {provider} is not allowed in {self.mode} mode")
        self._check_next_profile()
        return self

    def _check_next_profile(self) -> None:
        """Require a candidate profile to sit beside a default one under another name."""
        candidate, current = self.embedding_next, self.tasks.embedding
        if candidate is None:
            return
        if current is None:
            raise ValueError("embedding_next needs tasks.embedding")
        if candidate.profile == current.profile:
            raise ValueError("embedding_next must use another profile name")
        for endpoint in [candidate] + ([candidate.fallback] if candidate.fallback else []):
            if not provider_allowed(self.mode, endpoint.provider):
                raise ValueError(f"embedding_next provider {endpoint.provider} is not allowed")
            if not provider_supports(endpoint.provider, AiTask.EMBEDDING):
                raise ValueError(f"provider {endpoint.provider} does not support embedding")

    def embedding_profiles(self) -> tuple[EmbeddingTaskConfig, ...]:
        """Return the configured embedding profiles, the default one first."""
        return tuple(item for item in (self.tasks.embedding, self.embedding_next) if item)


class AssistantConfig(StrictModel):
    """Limits of the search assistant."""

    max_tool_rounds: int = Field(default=3, ge=1, le=5)
    max_results: int = Field(default=12, ge=1, le=50)
    history_messages: int = Field(default=20, ge=2, le=100)
    retention_days: int = Field(default=30, ge=1, le=3650)


class MatchingConfig(StrictModel):
    """Comparison of a search with asset descriptions by the assistant model."""

    max_candidates: int = Field(default=30, ge=MIN_COMPARED_FILES, le=MAX_COMPARED_FILES)
    min_percent: int = Field(default=40, ge=1, le=100)
    timeout_seconds: float = Field(default=60.0, gt=0, le=600)


class SearchConfig(StrictModel):
    """Method, ranking, relevance threshold and query embedding of search."""

    method: SearchMethod = SearchMethod.COMBINED
    rrf_k: int = Field(default=60, ge=1, le=1000)
    min_similarity: float = Field(default=0.3, ge=-1.0, le=1.0)
    max_candidates: int = Field(default=200, ge=10, le=2000)
    query_timeout_seconds: float = Field(default=5.0, gt=0, le=60)
    query_cache_seconds: int = Field(default=600, ge=0, le=86_400)
    matching: MatchingConfig = Field(default_factory=MatchingConfig)
    assistant: AssistantConfig = Field(default_factory=AssistantConfig)


class EventsConfig(StrictModel):
    """How assets are grouped into event suggestions."""

    gap_hours: int = Field(default=8, ge=1, le=168)
    min_assets: int = Field(default=3, ge=2, le=1000)


class SharingConfig(StrictModel):
    """Lifetime of opened share links and protection of share passwords."""

    session_minutes: int = Field(default=60, ge=5, le=1440)
    failures_per_share: int = Field(default=10, ge=1, le=1000)
    failures_per_ip: int = Field(default=50, ge=1, le=10000)
    window_minutes: int = Field(default=15, ge=1, le=1440)


class BackupConfig(StrictModel):
    """Scheduled backup settings."""

    enabled: bool = False
    schedule: CronExpression = "0 3 * * *"
    destination_ref: SecretRef | None = None
    password_ref: SecretRef = "backup_password"
    s3_access_key_ref: SecretRef | None = None
    s3_secret_key_ref: SecretRef | None = None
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


DEFAULT_ENTRA_TENANT = "organizations"


class GoogleDriveEndpoints(StrictModel):
    """Addresses of Google's sign-in and Drive services."""

    authorize_url: AnyHttpUrl = AnyHttpUrl("https://accounts.google.com/o/oauth2/v2/auth")
    token_url: AnyHttpUrl = AnyHttpUrl("https://oauth2.googleapis.com/token")
    revoke_url: AnyHttpUrl = AnyHttpUrl("https://oauth2.googleapis.com/revoke")
    api_url: AnyHttpUrl = AnyHttpUrl("https://www.googleapis.com/drive/v3")


class GoogleDriveConfig(GoogleDriveEndpoints):
    """The Google OAuth client that the operator registered for Drive sources."""

    client_id: str = Field(min_length=1, max_length=255)
    client_secret_ref: SecretRef


class MicrosoftEndpoints(StrictModel):
    """Addresses of Microsoft's sign-in and Graph services."""

    authority_url: AnyHttpUrl = AnyHttpUrl("https://login.microsoftonline.com")
    graph_url: AnyHttpUrl = AnyHttpUrl("https://graph.microsoft.com/v1.0")


class MicrosoftConfig(MicrosoftEndpoints):
    """The Microsoft Entra app that the operator registered for OneDrive and SharePoint."""

    client_id: str = Field(min_length=1, max_length=255)
    client_secret_ref: SecretRef
    tenant: EntraTenant = DEFAULT_ENTRA_TENANT


class ConnectorsConfig(StrictModel):
    """Cloud drive connectors; each one is available only when its OAuth app is set."""

    google_drive: GoogleDriveConfig | None = None
    microsoft: MicrosoftConfig | None = None
    allow_insecure_http: bool = False

    @model_validator(mode="after")
    def check_https(self) -> Self:
        """Require HTTPS provider addresses unless HTTP is allowed for development."""
        urls: list[AnyHttpUrl] = []
        if self.google_drive is not None:
            google = self.google_drive
            urls += [google.authorize_url, google.token_url, google.revoke_url, google.api_url]
        if self.microsoft is not None:
            urls += [self.microsoft.authority_url, self.microsoft.graph_url]
        if not self.allow_insecure_http and any(url.scheme != "https" for url in urls):
            raise ValueError(
                "connector addresses must use https unless allow_insecure_http is true"
            )
        return self


class UpdatesConfig(StrictModel):
    """Where the instance looks for new versions; the request holds no data about it."""

    check: bool = True
    releases_url: AnyHttpUrl = AnyHttpUrl(
        "https://api.github.com/repos/framevory/framevory/releases"
    )


class FramevoryConfig(StrictModel):
    """Complete instance configuration, schema version 1."""

    schema_version: Literal[1]
    instance: InstanceConfig
    database: DatabaseConfig = Field(default_factory=DatabaseConfig)
    redis: RedisConfig = Field(default_factory=RedisConfig)
    storage: StorageConfig = Field(default_factory=StorageConfig)
    media: MediaConfig = Field(default_factory=MediaConfig)
    ai: AiConfig = Field(default_factory=AiConfig)
    search: SearchConfig = Field(default_factory=SearchConfig)
    events: EventsConfig = Field(default_factory=EventsConfig)
    sharing: SharingConfig = Field(default_factory=SharingConfig)
    backup: BackupConfig = Field(default_factory=BackupConfig)
    security: SecurityConfig = Field(default_factory=SecurityConfig)
    auth: AuthConfig = Field(default_factory=AuthConfig)
    connectors: ConnectorsConfig = Field(default_factory=ConnectorsConfig)
    updates: UpdatesConfig = Field(default_factory=UpdatesConfig)
