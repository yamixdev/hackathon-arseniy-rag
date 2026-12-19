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


def test_new_binary_format_is_a_channel_policy_without_application_changes():
    """Registering a format only changes the composition of its upload channel."""
    from app.application.documents import UploadPolicy

    policy = UploadPolicy(frozenset({".sample"}), frozenset())
    policy.validate("guide.sample", b"\xff")


def test_modified_uploaded_extraction_is_not_reused(tmp_path):
    """Valid JSON still requires a checksum matching the extracted payload."""
    import hashlib
    import json

    from app.infrastructure.cache.uploads import UploadedContentCache

    cache = UploadedContentCache(tmp_path / "cache.db")
    digest = hashlib.sha256(b"sensor").hexdigest()
    content = ExtractedDocument((TextBlock("sensor"),))
    cache.put(digest, ".txt", content)
    stored = next(cache.root.glob("*.json"))
    original = stored.read_text(encoding="utf-8")
    stored.write_text(original.replace("sensor", "changed"), encoding="utf-8")
    assert cache.get(digest, ".txt") is None
    stored.write_text(json.dumps({}), encoding="utf-8")
    assert cache.get(digest, ".txt") is None
