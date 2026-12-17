"""Recovery and terminal states through application and HTTP boundaries."""

import time

from fastapi.testclient import TestClient

from app.application.evaluation import EvaluationQuestion
from app.bootstrap.config import Settings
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
            m.setattr(app.state.documents, "finish_upload", boom)
            m.setattr(app.state.documents, "rebuild_search", boom)
            upload = client.post("/api/documents", files={"file": ("a.txt", b"hello")}).json()
            wait_for(client, "/api/documents/" + upload["doc_id"], {"error"})
            task = client.post("/api/reindex").json()
            wait_for(client, "/api/reindex/" + task["task_id"], {"error"})
        task = client.post("/api/reindex").json()
        wait_for(client, "/api/reindex/" + task["task_id"], {"completed"})
