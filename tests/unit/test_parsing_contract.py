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


def test_upload_handler_accepts_an_independent_publisher_and_cache(tmp_path):
    """A cache hit and publication do not require a repository or a database attribute."""
    from app.application.jobs import Job
    from app.infrastructure.cache.uploads import UploadedContentCache
    from app.infrastructure.jobs.parser import UploadHandler
    from app.infrastructure.storage.originals import Originals

    originals = Originals(tmp_path / "blobs.db")
    digest = originals.put(b"\xff")
    cache = UploadedContentCache(tmp_path / "separate" / "cache.db")
    cache.put(digest, ".txt", ExtractedDocument((TextBlock("cached sensor", page=7),), pages=7))
    published = []

    def publish(doc_id, chunks, pages, corpus_id):
        published.append((doc_id, [c.text for c in chunks], pages, corpus_id))

    handler = UploadHandler(publish, originals, cache)
    handler(
        Job("one", "upload", {"digest": digest, "filename": "one.txt", "corpus_id": "other"}, 1)
    )
    assert published == [("one", ["cached sensor"], 7, "other")]


def test_folder_review_accepts_scoped_state_without_sqlite(tmp_path):
    """Preparation receives persistence capabilities rather than constructing repositories."""
    import json

    import pytest

    pytest.importorskip("docling")
    from app.application.ingestion import FolderState
    from app.infrastructure.parsing.folder import FolderSource

    source = tmp_path / "source"
    source.mkdir()
    from openpyxl import Workbook

    book = Workbook()
    book.active.append(["Sensor", "Calibration"])
    book.save(source / "one.xlsx")
    book.close()
    (source / "corpus-manifest.json").write_text(
        json.dumps({"documents": [{"source_path": "one.xlsx", "visibility": ["mielta"]}]}),
        encoding="utf-8",
    )
    reviewed = []
    folder = FolderSource(
        source,
        tmp_path / "work",
        lambda raw, expected: "",
        FolderState(lambda: None, reviewed.extend),
    )
    entries = folder.review()
    assert len(entries) == 1 and entries[0]["visibility"] == ["mielta"]
    assert [entry["id"] for entry in reviewed] == [entries[0]["id"]]
    assert not list(tmp_path.rglob("*.db"))


def test_failed_folder_publication_preserves_error_when_cleanup_also_fails():
    """A cleanup outage cannot replace the original publication failure."""
    import pytest

    pytest.importorskip("docling")
    from app.application.ingestion import PreparedCorpus
    from app.infrastructure.parsing.folder import FolderPublisher

    def reject(prepared):
        raise ValueError("publication failed")

    def unavailable_files():
        raise OSError("storage unavailable")

    with pytest.raises(ValueError, match="publication failed"):
        FolderPublisher(reject, unavailable_files).publish(PreparedCorpus((), "unused", 0))
