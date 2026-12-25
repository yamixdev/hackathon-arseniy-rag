"""Check the observable lifecycle of published document snapshots."""

import pytest

from app.application.errors import InfrastructureError
from app.bootstrap.maintenance import purge_document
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


def _sheet(folder, text):
    from openpyxl import Workbook

    book = Workbook()
    book.active.append(["Key", "Value"])
    book.active.append(["Data", text])
    book.save(folder / "a.xlsx")
    book.close()


@pytest.fixture
def publication(tmp_path):
    pytest.importorskip("docling")
    from app.bootstrap.ingestion import ingest_directory

    src = tmp_path / "src"
    src.mkdir()
    work = tmp_path / "work"
    db = Database(tmp_path / "kb.db")
    _sheet(src, "Initial")
    ingest_directory(src, work, db.path)
    return src, work, db


def test_period_rejected_before_conversion(publication):
    from app.bootstrap.ingestion import ingest_directory
    from app.infrastructure.parsing.inventory import write_json

    src, work, db = publication
    original = (work / "index.json").read_bytes()
    _sheet(src, "Changed")
    write_json(
        src / "corpus-manifest.json",
        {
            "documents": [
                {"source_path": "a.xlsx", "valid_from": "2025-01-01", "valid_to": "2024-01-01"}
            ]
        },
    )
    with pytest.raises(ValueError, match="Invalid effective period"):
        ingest_directory(src, work, db.path)
    assert (work / "index.json").read_bytes() == original
    assert Knowledge(db).search("Initial")


def test_sql_failure_keeps_published_files(publication):
    """A rejected transaction cannot replace the artifacts of the active snapshot."""

    from app.bootstrap.ingestion import ingest_directory

    source, work, database = publication
    before = (work / "index.json").read_bytes()
    markdown = {
        p.relative_to(work): p.read_bytes() for p in (work / "converted").rglob("document.md")
    }
    _sheet(source, "Changed")
    with database.connect() as connection:
        connection.execute(
            "CREATE TRIGGER reject_chunks BEFORE INSERT ON chunks "
            "BEGIN SELECT RAISE(ABORT, 'rejected'); END"
        )
    with pytest.raises(InfrastructureError):
        ingest_directory(source, work, database.path)
    assert (work / "index.json").read_bytes() == before
    assert all((work / p).read_bytes() == data for p, data in markdown.items())
    assert Knowledge(database).search("Initial")
    from app.infrastructure.storage.originals import Originals

    assert len(list(Originals(database.path).root.iterdir())) == 1


def test_restart_repairs_files_from_committed_snapshot(publication):
    """The durable pointer wins over an interrupted compatibility-file update."""
    from app.bootstrap.ingestion import ingest_directory

    source, work, database = publication
    original = (work / "index.json").read_bytes()
    (work / "index.json").write_text("interrupted", encoding="utf-8")
    (work / "published-manifest.json").write_text("interrupted", encoding="utf-8")
    ingest_directory(source, work, database.path)
    assert (work / "index.json").read_bytes() == original


def test_offline_purge_removes_managed_derived_content(publication):
    """Erasure covers prepared artifacts while leaving the supplied source alone."""
    source, work, database = publication
    documents = Documents(database)
    identifier = documents.list_documents(None, None, None, 50, 0)["items"][0]["id"]
    assert documents.delete(identifier)
    assert purge_document(database, identifier)
    assert (source / "a.xlsx").is_file()
    assert not any("Initial" in p.read_text(encoding="utf-8") for p in work.rglob("*.md"))
    assert not any("Initial" in p.read_text(encoding="utf-8") for p in work.rglob("index.json"))
