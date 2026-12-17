from dataclasses import dataclass

DAY_NAMES = ("Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat")
NAMED = {
    **{name.lower(): number for number, name in enumerate(DAY_NAMES)},
    **{
        name: number
        for number, name in enumerate(
            ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"),
            start=1,
        )
    },
}


class ScheduleError(ValueError):
    """Raised when a cron expression cannot become a systemd calendar."""


@dataclass(frozen=True)
class Field:
    """Allowed values of one cron field."""

    name: str
    low: int
    high: int


MINUTE = Field("minute", 0, 59)
HOUR = Field("hour", 0, 23)
DAY = Field("day of month", 1, 31)
MONTH = Field("month", 1, 12)
WEEKDAY = Field("day of week", 0, 7)


def _number(text: str, field: Field) -> int:
    """Parse one value, also a day or month name."""
    value = NAMED.get(text.lower()) if not text.isdigit() else int(text)
    if value is None or not field.low <= value <= field.high:
        raise ScheduleError(f"{text!r} is not a valid {field.name}")
    return value


def _values(text: str, field: Field) -> set[int]:
    """Expand one cron field into the values it matches."""
    values: set[int] = set()
    for part in text.split(","):
        base, _, step_text = part.partition("/")
        step = 1
        if step_text:
            if not step_text.isdigit() or int(step_text) < 1:
                raise ScheduleError(f"{part!r} has an invalid step")
            step = int(step_text)
        if base == "*":
            start, end = field.low, field.high
        elif "-" in base:
            first, _, last = base.partition("-")
            start, end = _number(first, field), _number(last, field)
        else:
            start = _number(base, field)
            end = field.high if step_text else start
        if start > end:
            raise ScheduleError(f"{part!r} has a range that ends before it starts")
        values.update(range(start, end + 1, step))
    return values


def _calendar(values: set[int], field: Field) -> str:
    """Write values as a systemd calendar component."""
    if values == set(range(field.low, field.high + 1)):
        return "*"
    return ",".join(f"{value:02d}" for value in sorted(values))


def on_calendar(cron: str) -> str:
    """Convert a five-field cron expression to a systemd OnCalendar value."""
    fields = cron.split()
    if len(fields) != 5:
        raise ScheduleError("a cron expression has five fields")
    minute, hour, day, month, weekday = fields
    days = _values(day, DAY)
    weekdays = {value % 7 for value in _values(weekday, WEEKDAY)}
    if day != "*" and weekday != "*":
        raise ScheduleError("use either a day of month or a day of week, not both")
    date = f"*-{_calendar(_values(month, MONTH), MONTH)}-{_calendar(days, DAY)}"
    time = f"{_calendar(_values(hour, HOUR), HOUR)}:{_calendar(_values(minute, MINUTE), MINUTE)}:00"
    if weekday == "*" or weekdays == set(range(7)):
        return f"{date} {time}"
    names = ",".join(DAY_NAMES[value] for value in sorted(weekdays))
    return f"{names} {date} {time}"
