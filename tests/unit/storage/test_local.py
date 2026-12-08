from pathlib import Path

import pytest

from framevory.storage.local import LocalFolderReader, PathEscapeError, relative_parts
from framevory.storage.ports import ByteRange, ObjectNotFoundError


@pytest.fixture
def media_root(tmp_path: Path) -> Path:
    """Return a root folder with media, other files, hidden files and links."""
    root = tmp_path / "root"
    (root / "a").mkdir(parents=True)
    (root / "a" / "b.jpg").write_bytes(b"\xff\xd8\xff" + b"1" * 10)
    (root / "a.png").write_bytes(b"png")
    (root / "c.mp4").write_bytes(b"0123456789")
    (root / "notes.txt").write_text("skip")
    (root / ".hidden.jpg").write_bytes(b"skip")
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret.jpg").write_bytes(b"secret")
    (root / "link.jpg").symlink_to(outside / "secret.jpg")
    (root / "linked-dir").symlink_to(outside, target_is_directory=True)
    return root


@pytest.mark.parametrize(
    "value",
    ["", "../a.jpg", "/etc/passwd", "a/../b.jpg", "a//b.jpg", "a\\b.jpg", "./a.jpg", "a\x00"],
)
def test_paths_that_could_escape_are_refused(value: str) -> None:
    """Absolute paths, parent references and odd separators are refused."""
    with pytest.raises(PathEscapeError):
        relative_parts(value)


def test_subfolder_outside_the_root_is_refused(media_root: Path) -> None:
    """A subfolder that is a link to another place cannot become a source."""
    with pytest.raises(PathEscapeError):
        LocalFolderReader.under(str(media_root), "linked-dir")
    with pytest.raises(PathEscapeError):
        LocalFolderReader.under(str(media_root), "../outside")


async def test_listing_skips_links_hidden_and_other_files(media_root: Path) -> None:
    """Only regular media files inside the root are listed, in path order."""
    reader = LocalFolderReader.under(str(media_root))
    ids = [info.external_id async for info in reader.iter_objects()]
    assert ids == ["a/b.jpg", "a.png", "c.mp4"]
    resumed = [info.external_id async for info in reader.iter_objects("a/b.jpg")]
    assert resumed == ["a.png", "c.mp4"]


async def test_reading_follows_no_links(media_root: Path) -> None:
    """A link inside the root cannot be read even when its name looks valid."""
    reader = LocalFolderReader.under(str(media_root))
    with pytest.raises(ObjectNotFoundError):
        await reader.stat("link.jpg")
    with pytest.raises(ObjectNotFoundError):
        await reader.stat("linked-dir/secret.jpg")


async def test_file_replaced_by_link_is_refused(media_root: Path, tmp_path: Path) -> None:
    """A file swapped for a link after listing cannot be read."""
    reader = LocalFolderReader.under(str(media_root))
    target = media_root / "c.mp4"
    target.unlink()
    target.symlink_to(tmp_path / "outside" / "secret.jpg")
    with pytest.raises(ObjectNotFoundError):
        _ = [chunk async for chunk in reader.open_stream("c.mp4")]


async def test_ranges_and_versions(media_root: Path) -> None:
    """Ranges return the requested bytes and the version follows size and time."""
    reader = LocalFolderReader.under(str(media_root))
    data = b"".join([chunk async for chunk in reader.open_stream("c.mp4", ByteRange(2, 5))])
    assert data == b"2345"
    before = await reader.stat("c.mp4")
    (media_root / "c.mp4").write_bytes(b"changed content")
    after = await reader.stat("c.mp4")
    assert before.version != after.version
    assert after.size == len(b"changed content")
