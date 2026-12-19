"""The import use case keeps publication behind complete preparation."""

import pytest

from app.application.ingestion import ImportCorpus, PreparedCorpus


class MemoryFiles:
    """An external-source stand-in without a filesystem or parser dependency."""

    def __init__(self, complete: bool) -> None:
        self.complete = complete
        self.visible = None

    def review(self):
        return [{"id": "a", "source_path": "a", "visibility": ["shared"]}]

    def convert(self, entry):
        return {"status": "success" if self.complete else "partial_success", "cached": False}

    def report(self, report):
        self.last_report = report

    def stage(self):
        return PreparedCorpus(("new",), "immutable-version", 1)

    def activate(self, prepared, summary):
        self.visible = prepared.snapshot


class MemoryIndex:
    """A replaceable publication boundary holding the prior version."""

    def __init__(self):
        self.documents = ("old",)

    def publish(self, prepared):
        self.documents = prepared.documents
        return len(prepared.documents)


def test_partial_preparation_never_replaces_publication():
    source, index = MemoryFiles(False), MemoryIndex()
    with pytest.raises(ValueError, match="incomplete"):
        ImportCorpus(source, index).run()
    assert index.documents == ("old",)
    assert source.visible is None


def test_prepared_version_is_published_before_it_becomes_visible():
    source, index = MemoryFiles(True), MemoryIndex()
    summary = ImportCorpus(source, index).run()
    assert index.documents == ("new",)
    assert source.visible == "immutable-version"
    assert summary["documents"] == summary["chunks"] == 1
