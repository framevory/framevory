import json
import re
import textwrap
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any

import httpx
from pydantic import AwareDatetime, BaseModel, TypeAdapter, ValidationError

from framevory import __version__
from framevory.common.clock import utcnow
from framevory.config.schema import UpdatesConfig
from framevory.db.context import set_worker_context
from framevory.jobs.models import Job
from framevory.updates.models import LatestRelease
from framevory.updates.settings import SINGLE_ROW, SessionFactory, UpdateSettingsLoader
from framevory.updates.versions import ReleaseVersion

CHECK_KIND = "updates.check"
MAX_RESPONSE_BYTES = 2 * 1024 * 1024
MAX_PAGE_URL_LENGTH = 500
RELEASES_PER_PAGE = 20
MAX_HIGHLIGHTS = 6
MAX_HIGHLIGHT_LENGTH = 240
_LINK = re.compile(r"\[([^\]]*)\]\([^)]*\)")
_MARKS = re.compile(r"\*\*|`")
_SENTENCE_END = re.compile(r"(?<=[.!?])\s")


class ReleaseAsset(BaseModel):
    """A file of a release."""

    name: str


class Release(BaseModel):
    """The part of a GitHub release that Framevory reads."""

    tag_name: str
    draft: bool = False
    prerelease: bool = False
    body: str | None = None
    html_url: str = ""
    published_at: AwareDatetime | None = None
    assets: tuple[ReleaseAsset, ...] = ()


_RELEASES = TypeAdapter(tuple[Release, ...])


@dataclass(frozen=True)
class NewRelease:
    """A release that this instance can install."""

    version: ReleaseVersion
    release: Release


def highlights(notes: str) -> list[str]:
    """Return the first sentence of the first list items of Markdown release notes."""
    items: list[str] = []
    open_item = False
    for line in notes.splitlines():
        if line.startswith(("- ", "* ")):
            items.append(line[2:])
            open_item = True
        elif open_item and line.startswith("  ") and line.strip():
            items[-1] += f" {line.strip()}"
        else:
            open_item = False
    texts = []
    for item in items[:MAX_HIGHLIGHTS]:
        plain = _MARKS.sub("", _LINK.sub(r"\1", item)).strip()
        first = _SENTENCE_END.split(plain, maxsplit=1)[0]
        texts.append(textwrap.shorten(first, MAX_HIGHLIGHT_LENGTH, placeholder="\u2026"))
    return [text for text in texts if text]


def newest_release(releases: tuple[Release, ...], current: str) -> NewRelease | None:
    """Return the newest installable release after the current version.

    Test versions count only when this instance runs a test version.
    """
    installed = ReleaseVersion.parse(current)
    if installed is None:
        return None
    found = []
    for release in releases:
        version = ReleaseVersion.parse(release.tag_name.removeprefix("v"))
        if version is None or release.draft or version <= installed:
            continue
        if (release.prerelease or version.is_prerelease) and not installed.is_prerelease:
            continue
        if any(asset.name == f"framevory-{version.text}.tar.gz" for asset in release.assets):
            found.append(NewRelease(version, release))
    return max(found, key=lambda item: item.version, default=None)


class ReleaseFeed:
    """Read the public list of releases; the request holds no data about the instance."""

    def __init__(self, http: httpx.AsyncClient, config: UpdatesConfig) -> None:
        self._http = http
        self._url = str(config.releases_url)

    async def read(self) -> tuple[Release, ...]:
        """Return the releases; raises HTTPError or ValueError when the answer is not usable."""
        headers = {"Accept": "application/vnd.github+json", "User-Agent": "Framevory"}
        params = {"per_page": str(RELEASES_PER_PAGE)}
        body = bytearray()
        async with self._http.stream("GET", self._url, headers=headers, params=params) as response:
            response.raise_for_status()
            async for chunk in response.aiter_bytes():
                body += chunk
                if len(body) > MAX_RESPONSE_BYTES:
                    raise ValueError("The list of releases is too large")
        data: Any = json.loads(body)
        return _RELEASES.validate_python(data)


class UpdateCheck:
    """Look once for a newer release and store what was found."""

    def __init__(
        self,
        session_factory: SessionFactory,
        feed: ReleaseFeed,
        settings: UpdateSettingsLoader,
        *,
        version: str = __version__,
        clock: Callable[[], datetime] = utcnow,
    ) -> None:
        self._session_factory = session_factory
        self._feed = feed
        self._settings = settings
        self._version = version
        self._clock = clock

    async def __call__(self, job: Job) -> None:
        """Run the check when it is on; a failed check keeps the release that is known."""
        async with self._session_factory() as db, db.begin():
            await set_worker_context(db)
            enabled = (await self._settings.read(db)).check
        if not enabled:
            return
        found: NewRelease | None = None
        error: str | None = None
        try:
            found = newest_release(await self._feed.read(), self._version)
        except httpx.HTTPError:
            error = "unreachable"
        except (ValueError, ValidationError):
            error = "invalid_answer"
        async with self._session_factory() as db, db.begin():
            await set_worker_context(db)
            stored = await db.get(LatestRelease, SINGLE_ROW)
            if stored is None:
                stored = LatestRelease(id=SINGLE_ROW, highlights=[])
                db.add(stored)
            stored.checked_at = self._clock()
            stored.error_code = error
            if error is None:
                _store(stored, found)


def _store(stored: LatestRelease, found: NewRelease | None) -> None:
    """Keep the newest release, or that there is none."""
    page = found.release.html_url if found else ""
    usable = page.startswith("https://") and len(page) <= MAX_PAGE_URL_LENGTH
    stored.version = found.version.text if found else None
    stored.highlights = highlights(found.release.body or "") if found else []
    stored.page_url = page if usable else None
    stored.published_at = found.release.published_at if found else None
