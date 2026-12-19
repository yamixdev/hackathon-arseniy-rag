import json
from time import monotonic, sleep

import httpx
from fastapi.testclient import TestClient

from app.application.errors import LLMTimeout
from app.bootstrap.config import Settings
from app.infrastructure.index_models import IndexedChunk, IndexedDocument
from app.infrastructure.persistence.sqlite.database import Database
from app.infrastructure.persistence.sqlite.demo import DEMO_DOCUMENTS
from app.infrastructure.persistence.sqlite.documents import Documents
from app.main import create_app
from app.presentation.schemas.ask import Answer


def indexed_settings(tmp_path):
    settings = Settings(db_path=tmp_path / "kb.db", llm_mode="mock", _env_file=None)
    db = Database(settings.db_path)
    db.initialize()
    diagnostics = IndexedDocument(
        id="diag",
        title="Демо: руководство по терминалу",
        source_path="synthetic",
        visibility=["shared"],
        chunks=[IndexedChunk(text="Команда pwd показывает текущий каталог.")],
    )
    Documents(db).import_documents([*DEMO_DOCUMENTS, diagnostics], if_empty=False)
    return settings


def test_short_diagnostic_question_can_be_answered(tmp_path):
    with TestClient(create_app(indexed_settings(tmp_path))) as client:
        response = client.post("/api/ask", json={"question": "Что делает pwd?"})
        assert response.status_code == 200
        assert response.json()["status"] == "ok"
        assert response.json()["sources"][0]["doc_id"] == "diag"
        vague = client.post("/api/ask", json={"question": "Сколько стоит?"})
        assert vague.json()["status"] == "clarification"


def test_companies_match_task_and_ambiguity_requests_scope(tmp_path):
    with TestClient(create_app(indexed_settings(tmp_path))) as client:
        companies = client.get("/api/companies").json()["companies"]
        assert {company["name"] for company in companies} == {"Миэлта", "СмартАгро", "Агродинамика"}

        question = {"question": "Каков срок действия договора Миэлты?"}
        response = client.post("/api/ask", json=question).json()
        assert response["status"] == "ok"
        assert {source["company"] for source in response["sources"]} == {"mielta"}

        foreign = client.post("/api/ask", json={**question, "company": "smartagro"}).json()
        assert foreign["status"] == "no_answer"
        assert foreign["sources"] == []
        ambiguous = client.post("/api/ask", json={"question": "Каков срок действия договора?"})
        assert ambiguous.json()["status"] == "clarification"
        assert {option["id"] for option in ambiguous.json()["options"]} == {"mielta", "smartagro"}


def test_model_sees_the_exact_question(tmp_path):
    exact = "Какие тарифы  на\nабонентское обслуживание?"
    calls = []

    def provider(request):
        calls.append(json.loads(json.loads(request.content)["messages"][1]["content"]))
        answer = {"answer": "См. тарифы [1].", "used": [1], "confidence": "high", "missing": False}
        return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps(answer)}}]})

    settings = indexed_settings(tmp_path).model_copy(
        update={
            "llm_mode": "real",
            "llm_base_url": "https://provider.test/v1",
            "llm_model": "local-test",
            "llm_api_key": type(Settings().llm_api_key)("test-key"),
        }
    )
    with TestClient(create_app(settings, transport=httpx.MockTransport(provider))) as client:
        response = client.post("/api/ask", json={"question": exact})
        assert response.status_code == 200
        assert response.json()["status"] == "ok"
        assert calls[0]["question"] == exact


def test_batch_preserves_questions_and_continues_after_timeout(tmp_path, monkeypatch):
    app = create_app(indexed_settings(tmp_path))
    rows = [
        {"id": 8, "question": "Первый  вопрос\nкак есть?", "expected_answer": "Секретный эталон"},
        {"id": 2, "question": "Сбой второго вопроса?"},
        {"id": 4, "question": "Третий вопрос после ошибки?"},
    ]
    text = "\n".join(json.dumps(row, ensure_ascii=False) for row in rows)
    asked = []

    async def answer(payload, *, evaluation=False):
        assert evaluation
        assert payload.history == []
        asked.append(payload.question)
        if payload.question == rows[1]["question"]:
            raise LLMTimeout
        return Answer(status="ok", answer_md="Ответ", missing_info=False)

    with TestClient(app) as client:
        monkeypatch.setattr(app.state.answers, "answer", answer)
        upload = client.post("/api/evaluations", files={"file": ("sample.jsonl", text)})
        assert upload.status_code == 202
        first = upload.json()["id"]
        assert completed(client, first)["processed"] == 3
        export = client.get(f"/api/evaluations/{first}/results")
        assert export.status_code == 200
        assert "attachment" in export.headers["content-disposition"]
        output = [json.loads(line) for line in export.text.splitlines()]
        assert [row["id"] for row in output] == [8, 2, 4]
        assert [row["question"] for row in output] == [row["question"] for row in rows]
        assert output[1]["error"] == "LLM_TIMEOUT"
        assert output[2]["answer"] == "Ответ"
        assert "Секретный эталон" not in export.text

        repeat = client.post(f"/api/evaluations/{first}/repeat")
        assert repeat.status_code == 202
        completed(client, repeat.json()["id"])
        assert repeat.json()["id"] != first
        assert asked == [row["question"] for row in rows] * 2


def test_root_serves_application(tmp_path):
    with TestClient(create_app(indexed_settings(tmp_path))) as client:
        assert client.get("/", follow_redirects=False).status_code == 200
        assert 'id="chat-form"' in client.get("/").text
        assert 'id="evaluation-form"' in client.get("/").text


def test_xlsx_with_official_columns_and_invalid_files(tmp_path):
    from io import BytesIO

    from openpyxl import Workbook

    workbook = Workbook()
    sheet = workbook.active
    sheet.append(["№", "Категория", "Сложность", "Тип", "Вопрос", "Ожидаемый ответ", "Источник(и)"])
    sheet.append(
        [5, "Команды", "базовый", "факт", "Что делает pwd?", "Ответ для судьи", "Источник"]
    )
    file = BytesIO()
    workbook.save(file)
    with TestClient(create_app(indexed_settings(tmp_path))) as client:
        response = client.post(
            "/api/evaluations", files={"file": ("questions.xlsx", file.getvalue())}
        )
        assert response.status_code == 202
        completed(client, response.json()["id"])
        output = client.get(f"/api/evaluations/{response.json()['id']}/results").json()
        assert output["id"] == 5
        assert output["question"] == "Что делает pwd?"
        assert output["sources_found"] == ["Демо: руководство по терминалу"]
        assert output["error"] == ""
        assert "Ответ для судьи" not in json.dumps(output, ensure_ascii=False)

        broken = client.post("/api/evaluations", files={"file": ("bad.xlsx", b"not an xlsx")})
        assert broken.status_code == 400
        assert broken.json()["error"]["code"] == "INVALID_EVALUATION_FILE"


def test_batch_keeps_fallback_and_records_provider_timeout(tmp_path):
    exact = "Какие тарифы  на\nабонентское обслуживание?"
    calls = []

    def provider(request):
        calls.append(json.loads(json.loads(request.content)["messages"][1]["content"]))
        raise httpx.ReadTimeout("test timeout", request=request)

    settings = indexed_settings(tmp_path).model_copy(
        update={
            "llm_mode": "real",
            "llm_base_url": "https://provider.test/v1",
            "llm_model": "local-test",
            "llm_api_key": type(Settings().llm_api_key)("test-key"),
        }
    )
    with TestClient(create_app(settings, transport=httpx.MockTransport(provider))) as client:
        data = json.dumps({"id": 13, "question": exact, "expected_answer": "SECRET"})
        response = client.post("/api/evaluations", files={"file": ("questions.jsonl", data)})
        status = completed(client, response.json()["id"])
        assert status["errors"] == 1
        completed(client, response.json()["id"])
        output = client.get(f"/api/evaluations/{response.json()['id']}/results").json()
        assert output["question"] == exact
        assert output["error"] == "LLM_TIMEOUT"
        assert output["sources_found"]
        assert "550 рублей" in output["answer"]
        assert len(calls) == 1
        assert calls[0]["question"] == exact
        assert "SECRET" not in json.dumps(calls, ensure_ascii=False)


def completed(client: TestClient, run_id: str) -> dict:
    """Wait for a bounded public terminal state without relying on TestClient scheduling."""
    deadline = monotonic() + 10
    while monotonic() < deadline:
        status = client.get(f"/api/evaluations/{run_id}").json()
        if status["status"] in {"completed", "failed"}:
            return status
        sleep(0.02)
    raise AssertionError("Evaluation did not complete")
