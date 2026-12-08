from datetime import UTC, datetime, timedelta

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from framevory.auth.models import AuthMethod, User, UserStatus
from framevory.auth.sessions import SessionService
from framevory.config.schema import SecurityConfig
from integration.support import MakeUser

START = datetime(2026, 1, 1, 12, tzinfo=UTC)


class FakeClock:
    """Clock that tests move forward by hand."""

    def __init__(self) -> None:
        self.now = START

    def __call__(self) -> datetime:
        """Return the current fake time."""
        return self.now


async def test_session_expires_after_idle_timeout(
    app_sessions: async_sessionmaker[AsyncSession], make_user: MakeUser
) -> None:
    """A session unused for longer than the idle timeout is rejected."""
    user = await make_user("ada@example.com")
    clock = FakeClock()
    service = SessionService(SecurityConfig(session_idle_hours=1, session_absolute_hours=24), clock)
    async with app_sessions() as db, db.begin():
        issued = await service.issue(db, user.id, AuthMethod.PASSWORD)
    clock.now = START + timedelta(minutes=50)
    async with app_sessions() as db, db.begin():
        assert await service.authenticate(db, issued.token) is not None
    clock.now = START + timedelta(minutes=50 + 61)
    async with app_sessions() as db, db.begin():
        assert await service.authenticate(db, issued.token) is None


async def test_activity_cannot_extend_past_absolute_lifetime(
    app_sessions: async_sessionmaker[AsyncSession], make_user: MakeUser
) -> None:
    """Regular use keeps a session alive only until its absolute expiry."""
    user = await make_user("ada@example.com")
    clock = FakeClock()
    service = SessionService(SecurityConfig(session_idle_hours=1, session_absolute_hours=3), clock)
    async with app_sessions() as db, db.begin():
        issued = await service.issue(db, user.id, AuthMethod.PASSWORD)
    for minutes in range(30, 180, 30):
        clock.now = START + timedelta(minutes=minutes)
        async with app_sessions() as db, db.begin():
            assert await service.authenticate(db, issued.token) is not None
    clock.now = START + timedelta(hours=3)
    async with app_sessions() as db, db.begin():
        assert await service.authenticate(db, issued.token) is None


async def test_disabled_user_loses_sessions(
    app_sessions: async_sessionmaker[AsyncSession], make_user: MakeUser
) -> None:
    """Disabling an account invalidates its existing sessions."""
    user = await make_user("ada@example.com")
    service = SessionService(SecurityConfig())
    async with app_sessions() as db, db.begin():
        issued = await service.issue(db, user.id, AuthMethod.PASSWORD)
        (await db.get_one(User, user.id)).status = UserStatus.DISABLED
    async with app_sessions() as db, db.begin():
        assert await service.authenticate(db, issued.token) is None


async def test_unknown_token_is_rejected(app_sessions: async_sessionmaker[AsyncSession]) -> None:
    """A token that was never issued matches no session."""
    async with app_sessions() as db, db.begin():
        assert await SessionService(SecurityConfig()).authenticate(db, "made-up-token") is None
