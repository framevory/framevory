import pytest

from framevory.updates.versions import ReleaseVersion, is_newer


def test_versions_have_the_semantic_order() -> None:
    """Numbers compare as numbers, and a pre-release comes before its release."""
    ordered = [
        "0.9.10",
        "1.0.0-alpha",
        "1.0.0-alpha.1",
        "1.0.0-beta.2",
        "1.0.0-beta.10",
        "1.0.0-beta.x",
        "1.0.0",
        "1.0.1",
        "1.2.0",
        "1.10.0",
    ]

    parsed = [ReleaseVersion.parse(text) for text in ordered]

    assert [version.text for version in sorted(filter(None, reversed(parsed)))] == ordered


@pytest.mark.parametrize(
    "text",
    [
        "",
        "1",
        "1.2",
        "v1.2.3",
        "1.2.3 ",
        "1.2.3-",
        "1.2.3-a/b",
        "1.2.3+build",
        "1.2.3\n",
        "\u0661.2.3",
    ],
)
def test_other_texts_are_not_versions(text: str) -> None:
    """Only the form that the server accepts is a version."""
    assert ReleaseVersion.parse(text) is None
    assert not is_newer(text, "0.0.1")
    assert not is_newer("9.9.9", text)
