from framevory_api.archive import unique_names


def test_names_in_an_archive_are_unique() -> None:
    """Files with the same name get a number, also when only the case differs."""
    names = ["a.jpg", "A.JPG", "a (2).jpg", "folder/a.jpg", "not-included.txt", "README"]
    assert list(unique_names(names)) == [
        "a.jpg",
        "A (2).JPG",
        "a (2) (2).jpg",
        "folder_a.jpg",
        "not-included (2).txt",
        "README",
    ]
