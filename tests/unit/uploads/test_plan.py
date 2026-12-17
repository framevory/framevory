import pytest

from framevory.common.errors import InvalidInputError
from framevory.uploads.service import MAX_PARTS, MIN_PART_BYTES, clean_name, plan_parts

MIB = 1024 * 1024


def test_small_files_use_one_part() -> None:
    """A file smaller than the minimum part size is sent in one part."""
    assert plan_parts(1) == (MIN_PART_BYTES, 1)
    assert plan_parts(MIN_PART_BYTES) == (MIN_PART_BYTES, 1)
    assert plan_parts(MIN_PART_BYTES + 1) == (MIN_PART_BYTES, 2)


def test_large_files_never_exceed_the_part_limit() -> None:
    """Part sizes grow in whole MiB so that no file needs more than 10 000 parts."""
    size = 200 * 1024 * MIB
    part_size, count = plan_parts(size)
    assert part_size % MIB == 0
    assert count <= MAX_PARTS
    assert part_size * count >= size


def test_file_names_keep_only_the_final_name() -> None:
    """Folder parts are removed and control characters are refused."""
    assert clean_name("../../etc/photo.jpg") == "photo.jpg"
    assert clean_name("C:\\Users\\me\\clip.mov") == "clip.mov"
    with pytest.raises(InvalidInputError):
        clean_name("bad\nname.jpg")
    with pytest.raises(InvalidInputError):
        clean_name("../")
