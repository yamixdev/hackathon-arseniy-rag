"""Extraction and chunking can be replaced independently."""

from app.domain.content import ExtractedDocument, TextBlock
from app.infrastructure.parsing.uploads import ParserRegistry, chunk_content


def test_registered_parser_does_not_depend_on_chunking():
    """A new format supplies source blocks to the existing chunk strategy."""
    registry = ParserRegistry()
    registry.register(
        ".sample",
        lambda raw: ExtractedDocument(
            (TextBlock(raw.decode(), page=7, locator="custom:1"),), pages=7
        ),
    )
    content = registry.extract("guide.sample", b"sensor")
    chunks, pages = chunk_content(content)
    assert pages == 7
    assert chunks[0].text == "sensor"
    assert chunks[0].page == 7
    assert chunks[0].locator is not None
    assert "custom:1" in chunks[0].locator
