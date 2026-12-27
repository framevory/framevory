from pathlib import Path

import pytest

from release_support import make_bundle, new_key


@pytest.fixture
def key(tmp_path: Path) -> Path:
    """Return a release signing key."""
    return new_key(tmp_path / "release.pem")


@pytest.fixture
def bundle(tmp_path: Path, key: Path) -> Path:
    """Return a signed bundle folder."""
    return make_bundle(tmp_path / "bundles", key, "1.2.3")
