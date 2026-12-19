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
