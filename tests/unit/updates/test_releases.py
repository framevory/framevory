from typing import Any

import httpx
import pytest

from framevory.config.schema import UpdatesConfig
from framevory.updates.releases import (
    MAX_HIGHLIGHT_LENGTH,
    MAX_HIGHLIGHTS,
    Release,
    ReleaseFeed,
    highlights,
    newest_release,
)

NOTES = """
### Added

- **Home** lists what needs [your attention](https://example.com/x). It also shows
  the last uploads.
- The `Library` page has filters
  for the type.

Text that is not a list item.
  Indented text.
* Another list style!
"""


def release(version: str, **changes: Any) -> Release:
    """Return a published release with its bundle."""
    values = {
        "tag_name": f"v{version}",
        "prerelease": "-" in version,
        "assets": [{"name": f"framevory-{version}.tar.gz"}, {"name": "release-key.pub"}],
    }
    return Release.model_validate({**values, **changes})


def newest(current: str, *releases: Release) -> str | None:
    """Return the version that the instance would install."""
    found = newest_release(releases, current)
    return found.version.text if found else None


def test_newest_release_is_offered() -> None:
    """The order of the list does not matter, and older or equal releases do not count."""
    releases = (release("1.2.0"), release("1.10.0"), release("1.9.0"))

    assert newest("1.2.0", *releases) == "1.10.0"
    assert newest("1.10.0", *releases) is None
    assert newest("unknown", *releases) is None


def test_test_versions_are_for_test_installations() -> None:
    """A stable instance never gets a pre-release."""
    releases = (release("1.1.0-beta.1"), release("1.0.0"), release("1.2.0", prerelease=True))

    assert newest("0.9.0", *releases) == "1.0.0"
    assert newest("1.0.0", *releases) is None
    assert newest("1.0.0-beta.2", *releases[:2]) == "1.1.0-beta.1"


def test_unusable_releases_are_skipped() -> None:
    """Drafts, other tags and releases without a bundle cannot be installed."""
    releases = (
        release("2.0.0", draft=True),
        release("2.0.0", tag_name="nightly"),
        release("2.0.0", assets=[{"name": "framevory-1.9.0.tar.gz"}]),
    )

    assert newest("1.0.0", *releases) is None


def test_notes_become_short_plain_texts() -> None:
    """Only the first sentence of each list item stays, without Markdown."""
    assert highlights(NOTES) == [
        "Home lists what needs your attention.",
        "The Library page has filters for the type.",
        "Another list style!",
    ]


def test_long_notes_are_cut() -> None:
    """A release with many or long items does not fill the dialog."""
    texts = highlights("\n".join(f"- {'word ' * 100}" for _ in range(20)))

    assert len(texts) == MAX_HIGHLIGHTS
    assert all(len(text) <= MAX_HIGHLIGHT_LENGTH for text in texts)


async def _read(answer: httpx.Response) -> tuple[list[httpx.Request], tuple[Release, ...]]:
    """Read one answer and return the request that was sent."""
    sent: list[httpx.Request] = []

    def respond(request: httpx.Request) -> httpx.Response:
        sent.append(request)
        return answer

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as http:
        return sent, await ReleaseFeed(http, UpdatesConfig()).read()


async def test_request_has_no_data_about_the_instance() -> None:
    """The request names the project only."""
    sent, releases = await _read(httpx.Response(200, json=[{"tag_name": "v1.0.0", "id": 7}]))

    assert [item.tag_name for item in releases] == ["v1.0.0"]
    (request,) = sent
    assert str(request.url) == (
        "https://api.github.com/repos/framevory/framevory/releases?per_page=20"
    )
    assert request.headers["user-agent"] == "Framevory"
    assert set(request.headers) == {
        "accept",
        "accept-encoding",
        "connection",
        "host",
        "user-agent",
    }


@pytest.mark.parametrize(
    ("answer", "error"),
    [
        (httpx.Response(403), httpx.HTTPError),
        (httpx.Response(302, headers={"location": "https://other.example"}), httpx.HTTPError),
        (httpx.Response(200, text="<html>"), ValueError),
        (httpx.Response(200, json={"message": "no"}), ValueError),
        (httpx.Response(200, content=b" " * (2 * 1024 * 1024 + 1)), ValueError),
    ],
)
async def test_unusable_answers_raise(answer: httpx.Response, error: type[Exception]) -> None:
    """Refusals, redirects, other content and very large answers are errors."""
    with pytest.raises(error):
        await _read(answer)
