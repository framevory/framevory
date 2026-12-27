from dataclasses import dataclass

from framevory.ai.models import ConfiguredBy
from framevory.ai.ports import Endpoint
from framevory.ai.registry import AiMode, AiTask
from framevory.config.schema import AiPricing, AiTaskConfig


@dataclass(frozen=True)
class TaskLimits:
    """Limits that apply to every request of a task."""

    timeout_seconds: float = 60.0
    max_retries: int = 2
    requests_per_minute: int | None = None
    max_input_bytes: int = 20 * 1024**2
    max_output_tokens: int = 4096

    @classmethod
    def of(cls, settings: AiTaskConfig | None) -> "TaskLimits":
        """Return the limits of a configured task, or the defaults."""
        if settings is None:
            return cls()
        return cls(
            float(settings.timeout_seconds),
            settings.max_retries,
            settings.requests_per_minute,
            settings.max_input_bytes,
            settings.max_output_tokens,
        )


@dataclass(frozen=True)
class Route:
    """One endpoint that may serve a task, with its accounting data."""

    endpoint: Endpoint
    configured_by: ConfiguredBy
    rate_scope: str
    pricing: AiPricing | None = None
    fallback: bool = False


@dataclass(frozen=True)
class TaskPlan:
    """Where requests of one task go: the primary route, then an optional fallback."""

    task: AiTask
    mode: AiMode
    limits: TaskLimits
    routes: tuple[Route, ...]
    profile: str | None = None
