import os
import time
from pathlib import Path

from framevory.media.scratch import STALE_SECONDS, WORK_PREFIX, remove_stale_work


def _folder(root: Path, name: str, age: float) -> Path:
    """Create a folder with one file and set its age in seconds."""
    path = root / name
    path.mkdir()
    (path / "original").write_bytes(b"data")
    stamp = time.time() - age
    os.utime(path, (stamp, stamp))
    return path


def test_removes_only_old_work_folders(tmp_path: Path) -> None:
    """Old work folders go; new ones, other folders and links stay."""
    old = _folder(tmp_path, f"{WORK_PREFIX}old", STALE_SECONDS + 60)
    new = _folder(tmp_path, f"{WORK_PREFIX}new", 60)
    other = _folder(tmp_path, "other", STALE_SECONDS + 60)
    link = tmp_path / f"{WORK_PREFIX}link"
    link.symlink_to(other, target_is_directory=True)
    os.utime(link, (0, 0), follow_symlinks=False)

    assert remove_stale_work(str(tmp_path)) == 1
    assert not old.exists()
    assert new.exists()
    assert other.exists()
    assert link.is_symlink()
