import argparse
import shlex
from pathlib import Path

import pytest

from framevory import cli
from framevory.backup.media import MediaMirrorError, object_path, verify_mirror
from framevory.config.loader import parse_config
from framevory.config.secrets import SecretResolver


@pytest.mark.parametrize("key", ["", "/abs", "a/../b", "./a", "a/", "a\\b", "a\x00b"])
def test_unsafe_object_keys_are_refused(tmp_path: Path, key: str) -> None:
    """Keys that would leave the mirror folder are refused."""
    with pytest.raises(MediaMirrorError):
        object_path(tmp_path, key)


def test_object_keys_map_below_the_mirror(tmp_path: Path) -> None:
    """Keys become files below the objects folder."""
    assert object_path(tmp_path, "tenants/a/b.jpg") == tmp_path / "objects/tenants/a/b.jpg"


def test_a_mirror_needs_its_manifest(tmp_path: Path) -> None:
    """A folder without a manifest is not a mirror."""
    with pytest.raises(MediaMirrorError, match="manifest"):
        verify_mirror(tmp_path)


async def test_backup_plan_prints_shell_assignments(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The plan converts the schedule and quotes values for the shell."""
    config = parse_config(
        {
            "schema_version": 1,
            "instance": {"public_url": "https://photos.example.com"},
            "backup": {
                "enabled": True,
                "schedule": "30 2 * * 1-5",
                "destination_ref": "backup_target",
                "retention_days": 30,
                "s3_access_key_ref": "backup_s3_access_key",
                "s3_secret_key_ref": "backup_s3_secret_key",
            },
        }
    )

    code = await cli._backup_plan(argparse.Namespace(), config, SecretResolver(tmp_path))

    assert code == 0
    values = dict(
        token.split("=", 1) for token in shlex.split(capsys.readouterr().out.replace("\n", " "))
    )
    assert values == {
        "BACKUP_ENABLED": "1",
        "BACKUP_ON_CALENDAR": "Mon,Tue,Wed,Thu,Fri *-*-* 02:30:00",
        "BACKUP_RETENTION_DAYS": "30",
    }
