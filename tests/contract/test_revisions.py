"""Corpus, history and publication contracts."""

import sqlite3
from datetime import date

import pytest

from app.domain.access import SearchScope
from app.infrastructure.index_models import IndexedChunk, IndexedDocument
from app.infrastructure.persistence.sqlite.database import Database
from app.infrastructure.persistence.sqlite.documents import Documents
from app.infrastructure.persistence.sqlite.knowledge import Knowledge


def record(text="old", start="2024-01-01", **kwargs):
    return IndexedDocument(
        id="manual",
        title="Sensor",
        source_path="a.md",
        visibility=["smartagro"],
        owner="mielta",
        valid_from=start,
        chunks=[IndexedChunk(text=text, locator="line 1")],
        **kwargs,
    )


def test_history_scope_rollback_and_purge(tmp_path):
    db = Database(tmp_path / "kb.db")
    db.initialize()
    store = Documents(db)
    search = Knowledge(db)
    store.import_documents([record()], if_empty=False)
    store.import_documents([record("parallel")], corpus_id="second", if_empty=False)
    assert not search.search("parallel")
    assert search.search("parallel", scope=SearchScope("second"))[0].doc_id == "manual"
    assert not search.search("old", scope=SearchScope(allowed=frozenset({"mielta"})))
    update = record("new", "2025-01-01", valid_to="2026-01-01")
    for _ in range(2):
        store.import_documents([update], if_empty=False)
    assert not search.search("old", as_of=date(2025, 1, 1))
    assert not search.search("new", as_of=date(2026, 1, 1))
    old = search.search("old", as_of=date(2024, 12, 31))[0]
    assert old.owner == "mielta" and old.locator == "line 1"
    assert search.search("new", as_of=date(2025, 1, 1))[0].revision != old.revision
    with db.connect() as conn:
        assert conn.execute("select count(*) from revisions").fetchone()[0] == 3
        conn.execute(
            "CREATE TRIGGER stop BEFORE INSERT ON chunks BEGIN SELECT RAISE(ABORT,'rollback'); END;"
        )
    with pytest.raises(sqlite3.IntegrityError):
        store.import_documents([record("broken", "2024-02-01")], if_empty=False)
    assert search.search("old", as_of=date(2024, 12, 31))
    assert not store.purge("manual")
    assert store.delete("manual")
    assert not search.search("old", as_of=date(2024, 12, 31))
    assert store.restore("manual")
    assert store.delete("manual")
    assert store.purge("manual")
    assert not store.restore("manual")
    assert search.search("parallel", scope=SearchScope("second"))


def test_refuse_legacy_database(tmp_path):
    db = Database(tmp_path / "old.db")
    with db.connect() as conn:
        conn.execute("CREATE TABLE documents (id TEXT)")
    with pytest.raises(RuntimeError, match="DB_PATH"):
        db.initialize()
