from collections.abc import Iterable, Mapping
from datetime import UTC, datetime, time
from decimal import Decimal

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from framevory import __version__
from framevory.common.clock import utcnow
from framevory.jobs.models import JobState

CONTENT_TYPE = "text/plain; version=0.0.4; charset=utf-8"
_JOBS = text("SELECT kind, state, jobs, oldest_due FROM job_overview()")
_TOTALS = text("SELECT metric, label, value FROM instance_metrics(:since)")
_HELP = {
    "build_info": ("gauge", "Version of the running Framevory build."),
    "organizations": ("gauge", "Organizations by state."),
    "jobs": ("gauge", "Background jobs by kind and state."),
    "jobs_oldest_waiting_seconds": ("gauge", "Age of the oldest job that is due and waits."),
    "assets": ("gauge", "Files by status, all organizations together."),
    "stored_bytes": ("gauge", "Bytes of uploaded originals in managed storage."),
    "ai_cost_today": ("gauge", "Estimated AI cost since midnight UTC, by currency."),
}
_LABEL = {"assets": "status", "organizations": "state", "ai_cost": "currency"}
_NAME = {"ai_cost": "ai_cost_today"}

type Sample = tuple[str, Mapping[str, str], float | int | Decimal]


async def render_metrics(db: AsyncSession) -> str:
    """Return instance totals in the Prometheus text format, without names or content."""
    now = utcnow()
    samples: list[Sample] = [("build_info", {"version": __version__}, 1)]
    oldest: datetime | None = None
    for kind, state, count, oldest_due in await db.execute(_JOBS):
        samples.append(("jobs", {"kind": kind, "state": state}, count))
        if state == JobState.PENDING and oldest_due is not None and oldest_due <= now:
            oldest = oldest_due if oldest is None else min(oldest, oldest_due)
    waiting = (now - oldest).total_seconds() if oldest is not None else 0
    samples.append(("jobs_oldest_waiting_seconds", {}, round(waiting, 3)))
    midnight = datetime.combine(now.date(), time.min, tzinfo=UTC)
    for metric, label, value in await db.execute(_TOTALS, {"since": midnight}):
        labels = {_LABEL[metric]: label} if metric in _LABEL else {}
        samples.append((_NAME.get(metric, metric), labels, value))
    return format_samples(samples)


def format_samples(samples: Iterable[Sample]) -> str:
    """Write samples with one HELP and TYPE line per metric, in the order of _HELP."""
    grouped: dict[str, list[Sample]] = {name: [] for name in _HELP}
    for sample in samples:
        if sample[0] in grouped:
            grouped[sample[0]].append(sample)
    lines: list[str] = []
    for name, (kind, description) in _HELP.items():
        metric = f"framevory_{name}"
        lines += [f"# HELP {metric} {description}", f"# TYPE {metric} {kind}"]
        for _, labels, value in grouped[name]:
            lines.append(f"{metric}{_labels(labels)} {_value(value)}")
    return "\n".join(lines) + "\n"


def _labels(labels: Mapping[str, str]) -> str:
    """Return a label set with escaped values, or nothing."""
    if not labels:
        return ""
    pairs = ",".join(f'{key}="{_escape(value)}"' for key, value in labels.items())
    return "{" + pairs + "}"


def _escape(value: str) -> str:
    """Escape a label value as the text format requires."""
    return value.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")


def _value(value: float | int | Decimal) -> str:
    """Return a sample value without exponent noise for integers."""
    if isinstance(value, int) or (isinstance(value, Decimal) and value == value.to_integral()):
        return str(int(value))
    return repr(float(value))
