import pytest

from framevory.install.schedule import ScheduleError, on_calendar


@pytest.mark.parametrize(
    ("cron", "calendar"),
    [
        ("0 3 * * *", "*-*-* 03:00:00"),
        ("*/15 * * * *", "*-*-* *:00,15,30,45:00"),
        ("30 */6 * * *", "*-*-* 00,06,12,18:30:00"),
        ("0 3 1 * *", "*-*-01 03:00:00"),
        ("0 3 * jan,jul *", "*-01,07-* 03:00:00"),
        ("0 3 * * 1-5", "Mon,Tue,Wed,Thu,Fri *-*-* 03:00:00"),
        ("0 3 * * 7", "Sun *-*-* 03:00:00"),
        ("0 3 * * sat,sun", "Sun,Sat *-*-* 03:00:00"),
        ("0 3 * * 0-7", "*-*-* 03:00:00"),
        ("5 4 10-12 * *", "*-*-10,11,12 04:05:00"),
    ],
)
def test_on_calendar(cron: str, calendar: str) -> None:
    """Cron expressions become systemd calendar values."""
    assert on_calendar(cron) == calendar


@pytest.mark.parametrize(
    "cron", ["0 3 * *", "60 3 * * *", "0 24 * * *", "0 3 5-1 * *", "*/0 * * * *", "0 3 1 * 1"]
)
def test_on_calendar_refuses_invalid_expressions(cron: str) -> None:
    """Invalid and ambiguous expressions are refused."""
    with pytest.raises(ScheduleError):
        on_calendar(cron)
