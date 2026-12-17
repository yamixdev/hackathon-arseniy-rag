import json

import httpx
import pytest
from fastapi.testclient import TestClient

from app.application.errors import LLMInvalidResponse
from app.application.models import Generation
from app.application.validation import render
from app.bootstrap.config import Settings
from app.infrastructure.persistence.sqlite.database import Database
from app.infrastructure.persistence.sqlite.demo import DEMO_DOCUMENTS
from app.infrastructure.persistence.sqlite.documents import Documents
from app.infrastructure.persistence.sqlite.knowledge import Fragment
from app.main import create_app

QUESTION = "Какие тарифы на абонентское обслуживание?"


@pytest.fixture
def settings(tmp_path):
    settings = Settings(db_path=tmp_path / "kb.db", llm_mode="mock", _env_file=None)
    db = Database(settings.db_path)
    db.initialize()
    Documents(db).import_documents(DEMO_DOCUMENTS, if_empty=True)
    return settings


def complete(data: dict) -> httpx.Response:
    return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps(data)}}]})


def provider_settings(settings):
    return settings.model_copy(
        update={
            "llm_mode": "real",
            "llm_model": "local-test",
            "llm_base_url": "https://provider.test/v1",
            "llm_api_key": type(settings.llm_api_key)("local-test-key"),
        }
    )


def test_mock_returns_real_page_and_section(settings):
    with TestClient(create_app(settings)) as client:
        response = client.post("/api/ask", json={"question": QUESTION})
        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "ok"
        assert data["sources"][0]["page"] == 2
        assert data["sources"][0]["section"] == "Тарифы"
        assert "[1]" in data["answer_md"]
        assert "550 рублей" in data["answer_md"]


def test_company_filter_applies_before_model_and_search(settings):
    requests = []

    def provider(request):
        fragments = json.loads(json.loads(request.content)["messages"][1]["content"])["fragments"]
        requests.append(fragments)
        return complete(
            {"answer": "Срок 24 месяца [1].", "used": [1], "confidence": "high", "missing": False}
        )

    transport = httpx.MockTransport(provider)
    with TestClient(create_app(provider_settings(settings), transport=transport)) as client:
        question = "Каков срок действия договора обслуживания?"
        answer = client.post("/api/ask", json={"question": question, "company": "smartagro"}).json()
        assert answer["status"] == "ok"
        assert requests and all(fragment["company"] != "mielta" for fragment in requests[0])
        assert answer["sources"][0]["company"] == "smartagro"
        assert answer["sources"][0]["page"] == 5
        results = client.get("/api/search", params={"q": question, "company": "smartagro"}).json()
        assert results["items"] and all(item["company"] != "mielta" for item in results["items"])

        foreign = client.post(
            "/api/ask",
            json={
                "question": "Каков срок действия договора Миэлты 2024 года?",
                "company": "smartagro",
            },
        )
        assert foreign.json()["status"] == "no_answer"
        wrong_year = client.post(
            "/api/ask",
            json={"question": "Каков срок действия договора обслуживания 2023 года?"},
        )
        assert wrong_year.json()["status"] == "no_answer"
        assert len(requests) == 1


def test_refusals_do_not_call_provider(settings):
    def unexpected_call(request):
        raise AssertionError("This question must not reach the provider")

    transport = httpx.MockTransport(unexpected_call)
    with TestClient(create_app(provider_settings(settings), transport=transport)) as client:
        for question, status in (
            ("Какая погода в Тамбове завтра?", "no_answer"),
            ("Сколько стоит?", "clarification"),
        ):
            response = client.post("/api/ask", json={"question": question})
            assert response.status_code == 200
            assert response.json()["status"] == status
            assert response.json()["sources"] == []


def test_provider_response_uses_stored_sources_and_cache(settings):
    received = []

    def provider(request):
        assert request.url.path == "/v1/chat/completions"
        received.append(request)
        return complete(
            {
                "answer": "Тариф «Стандарт» стоит 550 рублей [1].",
                "used": [1],
                "confidence": "high",
                "missing": False,
            }
        )

    transport = httpx.MockTransport(provider)
    with TestClient(create_app(provider_settings(settings), transport=transport)) as client:
        data = {"question": QUESTION}
        first = client.post("/api/ask", json=data).json()
        second = client.post("/api/ask", json={"question": f"  {QUESTION.upper()} "}).json()
        assert first["answer_md"] == second["answer_md"]
        assert first["request_id"] != second["request_id"]
        assert first["sources"][0]["doc_id"] == "demo-service"
        assert len(received) == 1
        assert client.get("/api/health").json()["llm"]["reachable"] is True

        changed = DEMO_DOCUMENTS[0].model_copy(deep=True)
        changed.chunks[0].page = 1
        Documents(Database(settings.db_path)).import_documents([changed], if_empty=False)
        third = client.post("/api/ask", json=data).json()
        assert third["sources"][0]["page"] == 1
        assert len(received) == 2


@pytest.mark.parametrize("failure", ["timeout", "rate_limit", "invalid_citation", "unauthorized"])
def test_failed_generation_degrades_to_grounded_excerpt(settings, failure, monkeypatch, caplog):

    calls = []

    def provider(request):
        calls.append(request)
        if failure == "timeout":
            raise httpx.ReadTimeout("local-test-key", request=request)
        if failure == "rate_limit":
            return httpx.Response(429)
        if failure == "unauthorized":
            return httpx.Response(401, text="local-test-key")
        return complete(
            {
                "answer": "Подставной тариф [999].",
                "used": [999],
                "confidence": "high",
                "missing": False,
            }
        )

    transport = httpx.MockTransport(provider)
    with TestClient(create_app(provider_settings(settings), transport=transport)) as client:
        response = client.post("/api/ask", json={"question": QUESTION})
        assert response.status_code == 200
        assert response.json()["status"] == "ok"
        assert response.json()["confidence"] == "low"
        assert "550 рублей" in response.json()["answer_md"]
        assert "Подставной" not in response.text
        if failure == "invalid_citation":
            assert response.json()["generation_error"] == "LLM_INVALID_RESPONSE"
            assert "некорректный формат ответа или ссылки" in response.json()["answer_md"]
        assert "local-test-key" not in response.text
        assert "local-test-key" not in caplog.text
        assert len(calls) == (2 if failure in {"timeout", "rate_limit"} else 1)


def test_model_can_refuse_with_candidates(settings):
    def provider(request):
        return complete({"answer": "fake", "used": [1], "confidence": "high", "missing": True})

    with TestClient(
        create_app(provider_settings(settings), transport=httpx.MockTransport(provider))
    ) as client:
        result = client.post("/api/ask", json={"question": QUESTION}).json()
        assert result["status"] == "no_answer"
        assert result["sources"] == []
        assert "fake" not in result["answer_md"]


def test_invalid_provider_url_uses_extractive_answer(settings):
    configured = provider_settings(settings).model_copy(
        update={"llm_base_url": "http://host:broken"}
    )
    with TestClient(create_app(configured)) as client:
        response = client.post("/api/ask", json={"question": QUESTION})
        assert response.status_code == 200
        assert response.json()["confidence"] == "low"
        assert response.json()["sources"][0]["page"] == 2


def test_numeric_placeholder_outside_candidate_list_is_rejected(settings):
    def provider(request):
        return complete(
            {
                "answer": "Корректный источник [1]. Неподтверждённое число [99999999999].",
                "used": [1],
                "confidence": "high",
                "missing": False,
            }
        )

    with TestClient(
        create_app(provider_settings(settings), transport=httpx.MockTransport(provider))
    ) as client:
        response = client.post("/api/ask", json={"question": QUESTION})
        assert response.status_code == 200
        assert response.json()["confidence"] == "low"
        assert "Неподтверждённое" not in response.json()["answer_md"]


def citation_fragments():
    """Provide three distinct stored sources for citation validation."""
    return [
        Fragment(
            chunk_id=number,
            doc_id=f"document-{number}",
            doc_title=f"Документ {number}",
            company="shared",
            doc_type="other",
            page=number,
            section=None,
            text="Напряжение питания от 8 до 55 В.",
            score=1.0,
            coverage=1.0,
        )
        for number in range(1, 4)
    ]


@pytest.mark.parametrize(
    ("text", "used", "expected_text", "source_order"),
    [
        ("Питание 8–55 В [1][2].", [1, 2], "Питание 8–55 В [1][2].", [1, 2]),
        ("Питание 8–55 В [2][1].", [2, 1], "Питание 8–55 В [1][2].", [2, 1]),
        ("Питание 8–55 В [1][2][3].", [1, 2, 3], "Питание 8–55 В [1][2][3].", [1, 2, 3]),
        ("Питание [2][1]. Защита [2].", [1, 2], "Питание [1][2]. Защита [1].", [2, 1]),
    ],
)
def test_adjacent_citations_keep_all_sources(text, used, expected_text, source_order):
    """Accept real provider output without losing citations in adjacent groups."""
    answer = render(
        Generation(answer=text, used=used, confidence="high", missing=False), citation_fragments()
    )
    assert answer.answer_md == expected_text
    assert [s.doc_id for s in answer.sources] == [f"document-{n}" for n in source_order]


@pytest.mark.parametrize(
    ("text", "used"),
    [
        ("Питание [1][999].", [1]),
        ("Питание [1][2].", [2]),
        ("Питание [1](https://example.test).", [1]),
        ("Питание [1][external].", [1]),
        ("Питание [1][2](https://example.test).", [1, 2]),
        ("Питание [1][2][external].", [1, 2]),
        ("Питание [1]: https://example.test", [1]),
        (r"Питание \[1].", [1]),
    ],
)
def test_adjacent_citations_do_not_bypass_source_validation(text, used):
    """Keep rejecting fake sources, mismatched IDs and Markdown link labels."""
    with pytest.raises(LLMInvalidResponse):
        render(
            Generation(answer=text, used=used, confidence="high", missing=False),
            citation_fragments(),
        )
