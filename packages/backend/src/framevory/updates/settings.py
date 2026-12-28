from dataclasses import dataclass
from zoneinfo import ZoneInfo, available_timezones

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from framevory.config.schema import UpdatesConfig
from framevory.updates.models import StoredUpdateSettings

SINGLE_ROW = 1
DEFAULT_HOUR = 3
DEFAULT_TIME_ZONE = "UTC"

type SessionFactory = async_sessionmaker[AsyncSession]


@dataclass(frozen=True)
class UpdateSettings:
    """Whether the instance looks for new versions, and when it installs them."""

    check: bool
    automatic: bool
    hour: int = DEFAULT_HOUR
    time_zone: str = DEFAULT_TIME_ZONE

    @property
    def zone(self) -> ZoneInfo:
        """Return the time zone of the hour."""
        return ZoneInfo(self.time_zone)


def is_time_zone(name: str) -> bool:
    """Tell whether a name is a known IANA time zone."""
    return name in available_timezones()


class UpdateSettingsLoader:
    """Read the update settings; the configuration file can turn the check off for good."""

    def __init__(self, config: UpdatesConfig) -> None:
        self.locked = not config.check

    async def read(self, db: AsyncSession) -> UpdateSettings:
        """Return the settings that apply now; automatic updates need the check."""
        stored = await db.get(StoredUpdateSettings, SINGLE_ROW)
        if stored is None:
            return UpdateSettings(check=not self.locked, automatic=False)
        check = stored.check_enabled and not self.locked
        return UpdateSettings(
            check=check,
            automatic=stored.automatic and check,
            hour=stored.hour,
            time_zone=stored.time_zone,
        )
