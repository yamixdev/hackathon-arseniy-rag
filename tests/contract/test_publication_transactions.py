"""Publication and upload failure boundaries survive adapter decomposition."""

import pytest

from app.application.errors import InfrastructureError
from app.application.ingestion import PreparedCorpus
from app.application.jobs import Jobs
from app.bootstrap.maintenance import artifact_collector
from app.infrastructure.index_models import IndexedChunk, IndexedDocument
from app.infrastructure.persistence.sqlite.catalog import Catalog
from app.infrastructure.persistence.sqlite.database import Database
from app.infrastructure.persistence.sqlite.documents import Documents
from app.infrastructure.persistence.sqlite.knowledge import Knowledge
from app.infrastructure.persistence.sqlite.publication import SQLiteCorpusPublication
from app.infrastructure.persistence.sqlite.tasks import SQLiteJobs
from app.infrastructure.storage.originals import Originals


def document(identifier, text):
    return IndexedDocument(
        id=identifier,
        title=identifier,
        source_path=identifier + ".txt",
        visibility=["shared"],
        chunks=[IndexedChunk(text=text)],
    )


def test_second_document_failure_rolls_back_first_document_and_publication_pointer(tmp_path):
    database = Database(tmp_path / "publication.db")
    publication = SQLiteCorpusPublication(database, source_root="source")
    publication.publish(
        PreparedCorpus((document("one", "redbefore"), document("two", "bluebefore")), "before", 2)
    )
    with database.connect() as conn:
        conn.execute(
            "CREATE TRIGGER reject_second BEFORE INSERT ON chunks "
            "WHEN new.text='rejected beta' BEGIN SELECT RAISE(ABORT,'rejected'); END"
        )
    with pytest.raises(InfrastructureError):
        publication.publish(
            PreparedCorpus(
                (document("one", "redafter"), document("two", "rejected beta")), "after", 2
            )
        )
    assert publication.active_snapshot() == "before"
    search = Knowledge(database)
    assert [hit.doc_id for hit in search.search("redbefore")] == ["one"]
    assert [hit.doc_id for hit in search.search("bluebefore")] == ["two"]
    assert not search.search("redafter")


def test_failed_job_insert_cannot_leave_an_indexing_document(tmp_path):
    database = Database(tmp_path / "upload.db")
    database.initialize()
    queue = SQLiteJobs(database)
    originals = Originals(database.path)
    service = Jobs(queue, Documents(database), originals.put, {}, lambda *a, **kw: None)
    with database.connect() as conn:
        conn.execute(
            "CREATE TRIGGER reject_job BEFORE INSERT ON jobs "
            "BEGIN SELECT RAISE(ABORT,'rejected'); END"
        )
    with pytest.raises(InfrastructureError):
        service.upload("one.txt", b"sensor", ["shared"], "default")
    assert Catalog(database).list_documents(None, None, None, 10, 0)["total"] == 0
    assert queue.pending() == []
    artifact_collector(database).collect()
    assert list(originals.root.iterdir()) == []


def test_failed_upload_publication_preserves_retry_and_success_is_idempotent(tmp_path):
    database = Database(tmp_path / "finish.db")
    database.initialize()
    documents = Documents(database)
    queue = SQLiteJobs(database)
    service = Jobs(queue, documents, Originals(database.path).put, {}, lambda *a, **kw: None)
    identifier = service.upload("one.txt", b"sensor", ["shared"], "default")
    chunks = [IndexedChunk(text="calibration sensor")]
    with database.connect() as conn:
        conn.execute(
            "CREATE TRIGGER reject_chunks BEFORE INSERT ON chunks "
            "BEGIN SELECT RAISE(ABORT,'rejected'); END"
        )
    with pytest.raises(InfrastructureError):
        documents.finish_upload(identifier, chunks, 1)
    record = Catalog(database).get(identifier)
    assert record is not None and record["status"] == "indexing"
    assert not Knowledge(database).search("calibration")
    with database.connect() as conn:
        conn.execute("DROP TRIGGER reject_chunks")
    documents.finish_upload(identifier, chunks, 1)
    first = Knowledge(database).search("calibration")
    documents.finish_upload(identifier, chunks, 1)
    assert first and Knowledge(database).search("calibration") == first
