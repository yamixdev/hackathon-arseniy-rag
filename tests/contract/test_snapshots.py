"""Check the observable lifecycle of published document snapshots."""

import pytest

from app.infrastructure.index_models import IndexedChunk, IndexedDocument
from app.infrastructure.persistence.sqlite.database import Database
from app.infrastructure.persistence.sqlite.documents import Documents
from app.infrastructure.persistence.sqlite.knowledge import Knowledge


@pytest.fixture
def store(tmp_path):
    db = Database(tmp_path / "test.db")
    db.initialize()
    return Documents(db), Knowledge(db)


def record(name, **kw):
    return IndexedDocument(
        id=name,
        title=name,
        source_path=name,
        visibility=kw.pop("visibility", ["shared"]),
        chunks=[IndexedChunk(text=name)],
        **kw,
    )


def test_moved_folder_still_retires_missing_files(store):
    docs, search = store
    docs.import_documents([record("old"), record("kept")], if_empty=False, source_root="before")
    docs.import_documents([record("other")], if_empty=False)
    docs.import_documents([record("kept")], if_empty=False, source_root="after")
    assert not search.search("old")
    assert search.search("other")
    assert search.search("kept")


def test_missing_returns_without_restoring_manual_deletion(store):
    docs, search = store
    docs.import_documents([record("back"), record("manual")], if_empty=False, source_root="here")
    assert docs.delete("manual")
    docs.import_documents([record("kept")], if_empty=False, source_root="here")
    entries = [{"id": name, "visibility": ["mielta"]} for name in ("back", "manual")]
    docs.restrict_access("default", entries)
    docs.import_documents(
        [record(e["id"], visibility=e["visibility"]) for e in entries],
        if_empty=False,
        source_root="here",
    )
    assert search.search("back", "mielta")
    assert not search.search("back", "smartagro")
    assert not search.search("manual", "mielta")
    assert docs.restore("manual")
    assert search.search("manual", "mielta")


def test_index_readiness_distinguishes_stored_and_effective_chunks(store):
    from datetime import date

    docs, search = store
    docs.import_documents(
        [
            record("past", valid_to=date(2000, 1, 1)),
            record("future", valid_from=date(2099, 1, 1), visibility=["mielta"]),
        ],
        if_empty=False,
    )
    assert search.stats()["chunks"] == 0
    assert search.stats()["stored_chunks"] == 2
    assert search.stats(as_of=date(1999, 12, 31))["chunks"] == 1
    assert search.stats(as_of=date(2000, 1, 1))["chunks"] == 0
    assert search.stats(as_of=date(2099, 1, 1))["documents"] == 1
    assert sum(c["documents"] for c in search.companies()) == 0
