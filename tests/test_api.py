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
