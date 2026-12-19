"""Parser-neutral content retained before choosing a chunking strategy."""

from dataclasses import dataclass


@dataclass(frozen=True)
class TextBlock:
    """One extracted source unit with an original coordinate."""

    text: str
    page: int | None = None
    section: str | None = None
    locator: str | None = None


@dataclass(frozen=True)
class ExtractedDocument:
    """Immutable extraction output independent of search window sizes."""

    blocks: tuple[TextBlock, ...]
    pages: int | None = None
