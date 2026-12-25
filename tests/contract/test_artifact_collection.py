"""Offline erasure keeps durable retries without holding SQL across file operations."""

import json
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from app.bootstrap.maintenance import artifact_collector, purge_document
from app.domain.content import ExtractedDocument, TextBlock
from app.infrastructure.cache.uploads import UploadedContentCache
from app.infrastructure.index_models import IndexedChunk, IndexedDocument
from app.infrastructure.persistence.sqlite.catalog import Catalog
from app.infrastructure.persistence.sqlite.database import Database
from app.infrastructure.persistence.sqlite.documents import Documents
from app.infrastructure.persistence.sqlite.garbage import SQLiteGarbageStore
from app.infrastructure.storage.originals import Originals


def test_offline_erasure_does_not_hold_a_writer_during_file_deletion(tmp_path, monkeypatch):
    database = Database(tmp_path / "collection.db")
    database.initialize()
    originals = Originals(database.path)
    digest = originals.put(b"unreferenced original")
    target = originals.path(digest)
    unlink = Path.unlink

    def remove(path, *args, **kwargs):
        if path == target:
            with closing(sqlite3.connect(database.path, timeout=0)) as writer:
                writer.execute("BEGIN IMMEDIATE")
                writer.rollback()
        return unlink(path, *args, **kwargs)

    monkeypatch.setattr(Path, "unlink", remove)
    artifact_collector(database).collect()
    assert not target.exists()


@pytest.mark.parametrize("failure", ["original", "extracted", "parsing"])
def test_offline_erasure_retries_every_remaining_file_after_partial_failure(
    tmp_path, monkeypatch, failure
):
    database = Database(tmp_path / "retry.db")
    database.initialize()
    originals = Originals(database.path)
    digest = originals.put(b"retired source")
    original = originals.path(digest)
    cache = UploadedContentCache(database.path)
    cache.put(digest, ".txt", ExtractedDocument((TextBlock("retired text"),)))
    extracted = next(cache.root.glob("*.json"))
    work = tmp_path / "work"
    retained = work / "parsing-cache" / "cache-key"
    retained.mkdir(parents=True)
    metadata = retained / "metadata.json"
    metadata.write_text(json.dumps({"sha256": digest}), encoding="utf-8")
    documents = Documents(database)
    documents.import_documents(
        [
            IndexedDocument(
                id="one",
                title="one",
                source_path="one.txt",
                visibility=["shared"],
                content_hash=digest,
                chunks=[IndexedChunk(text="retired text")],
            )
        ],
        if_empty=False,
        source_root="source",
        snapshot_path=str(work / "snapshots" / "active"),
    )
    assert documents.delete("one")
    unlink, read_text = Path.unlink, Path.read_text

    def remove(path, *args, **kwargs):
        if path == {"original": original, "extracted": extracted}.get(failure):
            raise PermissionError("injected file outage")
        return unlink(path, *args, **kwargs)

    def read(path, *args, **kwargs):
        if failure == "parsing" and path == metadata:
            raise PermissionError("injected file outage")
        return read_text(path, *args, **kwargs)

    with monkeypatch.context() as m:
        m.setattr(Path, "unlink", remove)
        m.setattr(Path, "read_text", read)
        with pytest.raises(PermissionError, match="injected"):
            purge_document(database, "one")
    assert Catalog(database).get("one") is None
    assert SQLiteGarbageStore(database).digests() == [digest]
    assert len(SQLiteGarbageStore(database).artifacts()) == 1
    artifact_collector(database).collect()
    artifact_collector(database).collect()
    assert not original.exists()
    assert cache.get(digest, ".txt") is None
    assert not retained.exists()
    assert SQLiteGarbageStore(database).artifacts() == []
    assert SQLiteGarbageStore(database).digests() == []
