from enum import StrEnum

MIN_COMPARED_FILES = 5
MAX_COMPARED_FILES = 200


class SearchMethod(StrEnum):
    """What finds files by meaning; every method also uses the words of the search."""

    COMBINED = "combined"
    EMBEDDINGS = "embeddings"
    AI = "ai"

    @property
    def uses_embeddings(self) -> bool:
        """Return whether search compares vectors."""
        return self is not SearchMethod.AI

    @property
    def uses_ai(self) -> bool:
        """Return whether the assistant model compares the search with descriptions."""
        return self is not SearchMethod.EMBEDDINGS
