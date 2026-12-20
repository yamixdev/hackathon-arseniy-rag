from fastapi.testclient import TestClient

from app.bootstrap.config import Settings
from app.main import create_app


def test_empty_index_reports_health_and_ask_returns_503(tmp_path):
    with TestClient(create_app(Settings(db_path=tmp_path / "kb.db"))) as client:
        health = client.get("/api/health")
        assert health.status_code == 200
        assert health.json()["status"] == "degraded"
        assert health.json()["index"]["chunks"] == 0

        response = client.post("/api/ask", json={"question": "Где посмотреть тарифы обслуживания?"})
        assert response.status_code == 503
        assert response.json()["error"]["code"] == "INDEX_NOT_READY"


def test_api_distinguishes_invalid_question_and_schema(tmp_path):
    with TestClient(create_app(Settings(db_path=tmp_path / "kb.db"))) as client:
        for question in (" ", "x" * 2001):
            response = client.post("/api/ask", json={"question": question})
            assert response.status_code == 400
            assert response.json()["error"]["code"] == "BAD_REQUEST"
        response = client.post(
            "/api/ask", content="{", headers={"Content-Type": "application/json"}
        )
        assert response.status_code == 400
        assert response.json()["error"]["code"] == "BAD_REQUEST"
        response = client.post("/api/ask", json={"question": 123})
        assert response.status_code == 422
        assert response.json()["error"]["code"] == "VALIDATION_ERROR"


def test_search_errors_keep_the_public_transport_contract(tmp_path):
    """Invalid queries and unsupported methods preserve stable codes and headers."""
    with TestClient(create_app(Settings(db_path=tmp_path / "errors.db"))) as client:
        blank = client.get("/api/search", params={"q": " "})
        assert blank.status_code == 400
        assert blank.json()["error"]["code"] == "BAD_REQUEST"
        unsupported = client.get("/api/ask")
        assert unsupported.status_code == 405
        assert "POST" in unsupported.headers["allow"]
        assert client.get("/api/unknown").status_code == 404


def test_storage_failure_is_reported_without_internal_sql(tmp_path):
    """A broken storage resource becomes a recoverable public error."""
    from app.infrastructure.persistence.sqlite.database import Database

    path = tmp_path / "resource.db"
    with TestClient(create_app(Settings(db_path=path))) as client:
        with Database(path).connect() as connection:
            connection.execute("DROP TABLE chunks")
        response = client.get("/api/health")
        assert response.status_code == 503
        assert response.json()["error"]["code"] == "RESOURCE_UNAVAILABLE"
        assert "SELECT" not in response.text
        assert "no such table" not in response.text
