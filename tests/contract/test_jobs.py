"""Recovery and terminal states through application and HTTP boundaries."""

import time

from fastapi.testclient import TestClient

from app.application.evaluation import EvaluationQuestion
from app.bootstrap.config import Settings
from app.bootstrap.maintenance import purge_document
from app.infrastructure.persistence.sqlite.database import Database
from app.main import create_app


def wait_for(client, path, terminal):
    end = time.monotonic() + 10
    while time.monotonic() < end:
        response = client.get(path)
        if response.json().get("status") in terminal:
            return response.json()
        time.sleep(0.02)
    raise AssertionError(path)


def test_restart_resumes_and_preserves_completed_work(tmp_path):
    settings = Settings(db_path=tmp_path / "jobs.db")
    app = create_app(settings)
    with TestClient(app):
        doc = app.state.jobs.upload("sample.md", b"sensor", ["shared"], "second")
        job = app.state.jobs.reindex()
        run = app.state.evaluations.start((EvaluationQuestion(1, "sensor"),))
    url = f"/api/documents/{doc}?corpus_id=second"
    for _ in range(2):
        with TestClient(create_app(settings)) as client:
            assert wait_for(client, url, {"indexed"})["chunks"] == 1
            wait_for(client, "/api/reindex/" + job["task_id"], {"completed"})
            assert (
                wait_for(client, "/api/evaluations/" + run["id"], {"completed"})["processed"] == 1
            )
            assert client.get("/api/documents/" + doc).status_code == 404
            assert client.delete(url).status_code == 204
            assert client.post(f"/api/documents/{doc}/restore?corpus_id=second").status_code == 204


def test_unexpected_failures_do_not_stick(tmp_path, monkeypatch):
    app = create_app(Settings(db_path=tmp_path / "jobs.db"))

    def boom(*args, **kwargs):
        raise RuntimeError("private")

    with TestClient(app) as client:
        with monkeypatch.context() as m:
            m.setitem(app.state.jobs.handlers, "upload", boom)
            m.setitem(app.state.jobs.handlers, "reindex", boom)
            upload = client.post("/api/documents", files={"file": ("a.txt", b"hello")}).json()
            wait_for(client, "/api/documents/" + upload["doc_id"], {"error"})
            task = client.post("/api/reindex").json()
            wait_for(client, "/api/reindex/" + task["task_id"], {"error"})
        task = client.post("/api/reindex").json()
        wait_for(client, "/api/reindex/" + task["task_id"], {"completed"})


def test_replay_after_commit_and_shared_original(tmp_path):
    import hashlib

    from app.infrastructure.persistence.sqlite.database import Database
    from app.infrastructure.persistence.sqlite.documents import Documents
    from app.infrastructure.storage.originals import Originals

    settings = Settings(db_path=tmp_path / "replay.db")
    app = create_app(settings)
    raw = b"same content"
    blob = Originals(settings.db_path).path(hashlib.sha256(raw).hexdigest())
    with TestClient(app):
        jobs = app.state.jobs
        first = jobs.upload("one.txt", raw, ["shared"], "default")
        job = jobs.store.claim(first)
        jobs.handlers["upload"](job)
        second = jobs.upload("two.txt", raw, ["mielta"], "default")
        jobs.run(second)
    with TestClient(create_app(settings)) as client:
        wait_for(client, "/api/documents/" + first, {"indexed"})
    db = Database(settings.db_path)
    with db.connect() as conn:
        assert conn.execute("select count(*) from chunks").fetchone()[0] == 2
        assert conn.execute("select count(*) from revisions").fetchone()[0] == 2
        assert conn.execute("select attempts from jobs where id=?", (first,)).fetchone()[0] == 2
    docs = Documents(db)
    assert docs.delete(first) and purge_document(db, first)
    assert blob.read_bytes() == raw
    assert docs.delete(second) and purge_document(db, second)
    assert not blob.exists()


def test_liveness_during_processing(tmp_path, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    app = create_app(Settings(db_path=tmp_path / "live.db"))
    started, release = Event(), Event()
    with TestClient(app) as client, ThreadPoolExecutor(max_workers=1) as pool:
        original = app.state.jobs.handlers["upload"]

        def slow(job):
            started.set()
            assert release.wait(5)
            original(job)

        monkeypatch.setitem(app.state.jobs.handlers, "upload", slow)
        submitted = pool.submit(client.post, "/api/documents", files={"file": ("a.txt", b"sensor")})
        try:
            assert started.wait(5)
            assert client.get("/api/health").json()["process"] == "alive"
        finally:
            release.set()
        assert submitted.result(timeout=5).status_code == 202


def test_batch_and_repeat_use_selected_corpus_and_date(tmp_path):
    import json

    settings = Settings(db_path=tmp_path / "scope.db")
    app = create_app(settings)
    with TestClient(app) as client:
        doc = client.post(
            "/api/documents?corpus_id=north&owner=mielta",
            files={"file": ("a.txt", b"sensor")},
            data={"visibility": "smartagro"},
        ).json()["doc_id"]
        info = wait_for(client, "/api/documents/" + doc + "?corpus_id=north", {"indexed"})
        assert info["owner"] == "mielta" and info["visibility"] == ["smartagro"]
        job = client.post(
            "/api/evaluations?corpus_id=north&as_of=2025-01-01",
            files={"file": ("check.jsonl", json.dumps({"id": 1, "question": "sensor"}))},
        ).json()
        for attempt in range(2):
            if attempt:
                job = client.post("/api/evaluations/" + job["id"] + "/repeat").json()
            url = "/api/evaluations/" + job["id"]
            wait_for(client, url, {"completed"})
            assert client.get(url + "/results").json()["sources_found"] == ["a"]


def test_uploaded_content_is_retained_before_chunking(tmp_path):
    """The original, extracted units and search fragments have separate lifetimes."""
    from app.infrastructure.cache.uploads import UploadedContentCache

    settings = Settings(db_path=tmp_path / "extraction.db")
    with TestClient(create_app(settings)) as client:
        response = client.post("/api/documents", files={"file": ("sample.txt", b"sensor")})
        doc_id = response.json()["doc_id"]
        wait_for(client, "/api/documents/" + doc_id, {"indexed"})
    import hashlib

    digest = hashlib.sha256(b"sensor").hexdigest()
    content = UploadedContentCache(settings.db_path).get(digest, ".txt")
    assert content is not None
    assert content.blocks[0].text == "sensor"
    documents = app_store(settings.db_path)
    assert documents.delete(doc_id) and purge_document(Database(settings.db_path), doc_id)
    assert UploadedContentCache(settings.db_path).get(digest, ".txt") is None


def app_store(path):
    from app.infrastructure.persistence.sqlite.database import Database
    from app.infrastructure.persistence.sqlite.documents import Documents

    return Documents(Database(path))


def test_reindex_job_restores_the_fts_projection_without_republishing(tmp_path):
    """The maintenance handler restores search while preserving the document revision."""
    settings = Settings(db_path=tmp_path / "maintenance.db")
    with TestClient(create_app(settings)) as client:
        identifier = client.post(
            "/api/documents", files={"file": ("one.txt", b"calibration sensor")}
        ).json()["doc_id"]
        wait_for(client, "/api/documents/" + identifier, {"indexed"})
        database = Database(settings.db_path)
        with database.connect() as conn:
            conn.execute("INSERT INTO chunks_fts (chunks_fts) VALUES ('delete-all')")
        assert client.get("/api/search", params={"q": "calibration"}).json()["items"] == []
        task = client.post("/api/reindex").json()["task_id"]
        wait_for(client, "/api/reindex/" + task, {"completed"})
        hits = client.get("/api/search", params={"q": "calibration"}).json()["items"]
        assert len(hits) == 1 and hits[0]["doc_id"] == identifier
        assert client.get("/api/documents/" + identifier).json()["chunks"] == 1
