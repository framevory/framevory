import re
from dataclasses import dataclass
from functools import total_ordering

MAX_VERSION_LENGTH = 64
# The same form that the framevory command of the server accepts.
_VERSION = re.compile(r"(\d{1,6})\.(\d{1,6})\.(\d{1,6})(?:-([0-9A-Za-z.]{1,32}))?", re.ASCII)


@total_ordering
@dataclass(frozen=True, eq=False)
class ReleaseVersion:
    """A semantic version; a pre-release comes before its release."""

    text: str
    numbers: tuple[int, ...]
    pre: tuple[str, ...]

    @classmethod
    def parse(cls, text: str) -> "ReleaseVersion | None":
        """Read a version such as 1.2.3 or 1.2.3-beta.1; None for any other text."""
        match = _VERSION.fullmatch(text)
        if match is None:
            return None
        *numbers, pre = match.groups()
        return cls(text, tuple(map(int, numbers)), tuple(pre.split(".")) if pre else ())

    @property
    def is_prerelease(self) -> bool:
        """Tell whether this version is a test version."""
        return bool(self.pre)

    def _key(self) -> tuple[object, ...]:
        """Order numbers as numbers, and numeric parts of a pre-release before words."""
        parts = tuple((0, int(p), "") if p.isdigit() else (1, 0, p) for p in self.pre)
        return (self.numbers, not self.pre, parts)

    def __eq__(self, other: object) -> bool:
        return isinstance(other, ReleaseVersion) and self._key() == other._key()

    def __lt__(self, other: "ReleaseVersion") -> bool:
        return self._key() < other._key()

    def __hash__(self) -> int:
        return hash(self._key())


def is_newer(candidate: str, current: str) -> bool:
    """Tell whether a version is newer than another one; False when one is not a version."""
    left, right = ReleaseVersion.parse(candidate), ReleaseVersion.parse(current)
    return left is not None and right is not None and left > right
