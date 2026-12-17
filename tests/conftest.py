import os
from pathlib import Path

import pytest

INTEGRATION_ENABLED = os.environ.get("FRAMEVORY_INTEGRATION") == "1"
INTEGRATION_DIR = Path(__file__).resolve().parent / "integration"


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    """Mark tests under tests/integration and skip them unless test services run."""
    skip = pytest.mark.skip(reason="set FRAMEVORY_INTEGRATION=1 with running test services")
    for item in items:
        if INTEGRATION_DIR in item.path.parents:
            item.add_marker(pytest.mark.integration)
            if not INTEGRATION_ENABLED:
                item.add_marker(skip)


@pytest.fixture(scope="session")
def repo_root() -> Path:
    """Return the repository root directory."""
    return Path(__file__).resolve().parent.parent
