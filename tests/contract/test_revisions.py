"""Corpus, history and publication contracts."""

import asyncio
from datetime import date

import pytest

from app.application.answering import AnswerQuestion
from app.application.errors import IndexNotReady, InfrastructureError
from app.application.models import AskCommand
from app.bootstrap.maintenance import purge_document
from app.domain.access import SearchScope
from app.infrastructure.index_models import IndexedChunk, IndexedDocument
from app.infrastructure.persistence.sqlite.database import Database
from app.infrastructure.persistence.sqlite.documents import Documents
from app.infrastructure.persistence.sqlite.knowledge import Knowledge, terms


def test_historical_search_miss_checks_availability_at_the_requested_date(tmp_path):
    database = Database(tmp_path / "history-miss.db")
    database.initialize()
    Documents(database).import_documents(
        [record("Calibration sensor", start="2020-01-01", valid_to="2021-01-01")],
        if_empty=False,
    )
    runner = AnswerQuestion(Knowledge(database), tokenize=terms)
    reply = asyncio.run(runner.answer(AskCommand("weather", as_of=date(2020, 6, 1))))
    assert reply.status == "no_answer"
    with pytest.raises(IndexNotReady):
        asyncio.run(runner.answer(AskCommand("weather", as_of=date(2022, 6, 1))))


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
    with pytest.raises(InfrastructureError):
        store.import_documents([record("broken", "2024-02-01")], if_empty=False)
    assert search.search("old", as_of=date(2024, 12, 31))
    assert not purge_document(db, "manual")
    assert store.delete("manual")
    assert not search.search("old", as_of=date(2024, 12, 31))
    assert store.restore("manual")
    assert store.delete("manual")
    assert purge_document(db, "manual")
    assert not store.restore("manual")
    assert search.search("parallel", scope=SearchScope("second"))


def test_refuse_legacy_database(tmp_path):
    db = Database(tmp_path / "old.db")
    with db.connect() as conn:
        conn.execute("CREATE TABLE documents (id TEXT)")
    with pytest.raises(RuntimeError, match="DB_PATH"):
        db.initialize()


def test_public_date_and_corpus_selection(tmp_path):
    from fastapi.testclient import TestClient

    from app.bootstrap.config import Settings
    from app.main import create_app

    db = Database(tmp_path / "versions.db")
    db.initialize()
    store = Documents(db)
    store.import_documents([record("initial")], corpus_id="north", if_empty=False)
    store.import_documents([record("current", "2025-01-01")], corpus_id="north", if_empty=False)
    with TestClient(create_app(Settings(db_path=db.path))) as client:
        for query, day in [("initial", "2024-06-02"), ("current", "2025-01-01")]:
            params = {"corpus_id": "north", "as_of": day}
            answer = client.post("/api/ask", json={"question": query, **params})
            assert answer.json()["sources"][0]["snippet"] == query
            assert answer.headers["x-request-id"] == answer.json()["request_id"]
            found = client.get("/api/search", params={"q": query, **params})
            assert found.json()["items"][0]["revision"] == answer.json()["sources"][0]["revision"]
        assert client.get("/api/search", params={"q": "initial"}).status_code == 503
        assert (
            client.post("/api/ask", json={"question": "q", "corpus_id": "../bad"}).status_code
            == 422
        )


def test_revoked_document_is_unavailable_by_identifier(tmp_path):
    """A direct identifier must not bypass a pending access restriction."""
    from fastapi.testclient import TestClient

    from app.bootstrap.config import Settings
    from app.main import create_app

    database = Database(tmp_path / "access.db")
    database.initialize()
    documents = Documents(database)
    documents.import_documents([record()], if_empty=False)
    documents.restrict_access("default", [{"id": "manual", "visibility": ["mielta"]}])
    with TestClient(create_app(Settings(db_path=database.path, _env_file=None))) as client:
        assert client.get("/api/documents").json()["total"] == 0
        assert client.get("/api/documents/manual").status_code == 404
