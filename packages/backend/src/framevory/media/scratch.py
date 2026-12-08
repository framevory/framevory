import shutil
import tempfile
import time
from pathlib import Path

WORK_PREFIX = "framevory-"
STALE_SECONDS = 24 * 3600


def remove_stale_work(root: str | None = None, max_age: float = STALE_SECONDS) -> int:
    """Delete work folders that a stopped worker left behind and return how many it deleted."""
    limit = time.time() - max_age
    removed = 0
    for path in Path(root or tempfile.gettempdir()).glob(f"{WORK_PREFIX}*"):
        try:
            if path.is_symlink() or not path.is_dir() or path.stat().st_mtime >= limit:
                continue
            shutil.rmtree(path)
        except OSError:
            continue
        removed += 1
    return removed
