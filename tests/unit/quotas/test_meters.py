from datetime import UTC, datetime
from decimal import Decimal

from framevory.quotas.service import Meter, Quotas, Usage, meters, month_start

START = datetime(2026, 12, 1, tzinfo=UTC)


def usage(
    *,
    stored_bytes: int = 0,
    images: int = 0,
    video_seconds: int = 0,
    ai_cost: dict[str, Decimal] | None = None,
) -> Usage:
    """Return the use of a month with nothing open."""
    return Usage(START, stored_bytes, 0, images, video_seconds, ai_cost or {})


def test_no_limits_give_no_meters() -> None:
    """An organization without quotas has nothing to alert on."""
    assert meters(Quotas(), usage(stored_bytes=10**12, images=10**6)) == []


def test_meters_follow_the_set_limits() -> None:
    """Each set limit gets a meter in its own unit; video is counted in minutes."""
    quotas = Quotas(
        storage_bytes=1000,
        video_minutes_per_month=10,
        ai_cost_per_month=Decimal("2.00"),
        ai_currency="EUR",
        warn_percent=50,
    )
    found = meters(
        quotas,
        usage(
            stored_bytes=400,
            video_seconds=330,
            ai_cost={"EUR": Decimal("2.00"), "USD": Decimal(9)},
        ),
    )
    assert [(m.name, m.used, m.limit, m.percent, m.state) for m in found] == [
        ("storage", Decimal(400), Decimal(1000), 40, "ok"),
        ("video_minutes", Decimal("5.5"), Decimal(10), 55, "warning"),
        ("ai_cost", Decimal("2.00"), Decimal("2.00"), 100, "exceeded"),
    ]


def test_cost_in_other_currencies_does_not_count() -> None:
    """Only AI cost in the quota currency fills the AI meter."""
    quotas = Quotas(ai_cost_per_month=Decimal(1), ai_currency="EUR")
    [meter] = meters(quotas, usage(ai_cost={"USD": Decimal(100)}))
    assert (meter.used, meter.state) == (Decimal(0), "ok")


def test_zero_limit_is_always_exceeded() -> None:
    """A limit of zero blocks all use."""
    meter = Meter("images", Decimal(0), Decimal(0), 80)
    assert (meter.percent, meter.state) == (100, "exceeded")


def test_month_start_is_the_first_utc_day() -> None:
    """Monthly limits reset at midnight UTC on the first day of the month."""
    assert month_start(datetime(2026, 12, 31, 23, 59, 59, 999, tzinfo=UTC)) == START
