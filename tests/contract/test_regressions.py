"""Public regression cases from the code quality audit."""

import json

import httpx
import pytest
from fastapi.testclient import TestClient
from openpyxl import Workbook
from pydantic import SecretStr, ValidationError

from app.bootstrap.config import Settings
from app.bootstrap.ingestion import ingest_directory
from app.infrastructure.index_models import IndexedChunk, IndexedDocument
from app.infrastructure.parsing.inventory import build_manifest, write_json
from app.infrastructure.persistence.sqlite.database import Database
from app.infrastructure.persistence.sqlite.documents import Documents
from app.main import create_app


def doc(key, text, visibility=None):
    """Build one source with one searchable fragment."""
    return IndexedDocument(
        id=key,
        title=key,
        source_path=key,
        visibility=visibility or ["shared"],
        chunks=[IndexedChunk(text=text)],
    )


@pytest.fixture
def documents(tmp_path):
    """Use a fresh SQLite database for each test."""
    database = Database(tmp_path / "test.db")
    database.initialize()
    return Documents(database)


@pytest.fixture
def chat(tmp_path):
    """Record the exact body presented to the simulated model."""
    calls = []

    def provider(request):
        payload = json.loads(request.content)
        calls.append(json.loads(payload["messages"][1]["content"]))
        answer = {"answer": "Ответ [1]", "used": [1], "missing": False, "confidence": "low"}
        return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps(answer)}}]})

    settings = Settings(
        _env_file=None,
        db_path=tmp_path / "chat.db",
        llm_mode="real",
        llm_base_url="https://test.invalid",
        llm_model="audit",
        llm_api_key=SecretStr("dummy"),
        abstain_threshold=0.5,
        top_k=8,
        llm_max_retries=0,
    )
    application = create_app(settings, transport=httpx.MockTransport(provider))
    with TestClient(application) as client:
        yield client, application.state.documents, calls


def test_recovery_keeps_reviewed_visibility(tmp_path):
    """A failed refresh must not erase the last reviewed metadata."""
    pytest.importorskip("docling")
    source = tmp_path / "source"
    source.mkdir()
    path = source / "manual.xlsx"
    book = Workbook()
    book.active.append(["Name", "Value"])
    book.active.append(["Coffee", 500])
    book.save(path)
    book.close()
    original = path.read_bytes()
    state = tmp_path / "ingestion"
    db = tmp_path / "kb.db"
    previous = build_manifest(source)
    entry = previous["documents"][0]
    entry["visibility"] = ["mielta"]
    write_json(state / "corpus-manifest.json", previous)
    docs = Documents(Database(db))
    ingest_directory(source, state, db)
    found = docs.get(entry["id"])
    assert found is not None
    assert found["visibility"] == ["mielta"]
    path.write_bytes(b"temporarily unreadable")
    with pytest.raises(ValueError):
        ingest_directory(source, state, db)
    found = docs.get(entry["id"])
    assert found is not None
    assert found["visibility"] == ["mielta"]
    path.write_bytes(original)
    ingest_directory(source, state, db)
    found = docs.get(entry["id"])
    assert found is not None
    assert found["visibility"] == ["mielta"]


def test_shared_is_exclusive_in_index_schema():
    """Use the same visibility rule for prepared JSON and live uploads."""
    with pytest.raises(ValidationError):
        doc("one", "Тариф", ["shared", "mielta"])


def test_comparison_does_not_depend_on_company_order(chat):
    """Reordering the same set of companies must not change the answer status."""
    client, docs, _ = chat
    choices = ["agrodinamika", "mielta"]
    statuses = []
    for order in [choices, choices[::-1]]:
        docs.import_documents([doc("one", "Тарифы Миэлта и СмартАгро", order)], if_empty=False)
        response = client.post("/api/ask", json={"question": "Сравни тарифы Миэлта и СмартАгро"})
        assert response.status_code == 200
        statuses.append(response.json()["status"])
    assert statuses[0] == statuses[1]


def test_prompt_excludes_rejected_fragment(chat):
    """Rejected candidates cannot be used as evidence in the outgoing prompt."""
    client, docs, calls = chat
    query = "Тариф абонентского обслуживания терминала"
    docs.import_documents(
        [
            doc("full", query + " 550 рублей", ["mielta"]),
            doc("partial", "Тариф другой услуги", ["smartagro"]),
        ],
        if_empty=False,
    )
    assert client.post("/api/ask", json={"question": query}).status_code == 200
    assert [f["company"] for f in calls[0]["fragments"]] == ["mielta"]


def test_answer_cache_preserves_command_case(chat):
    """A command differing only by case may have a different meaning."""
    client, docs, calls = chat
    docs.import_documents([doc("one", "Макрос CODE и code различаются")], if_empty=False)
    for query in ["Макрос CODE", "Макрос code"]:
        assert client.post("/api/ask", json={"question": query}).status_code == 200
    assert [call["question"] for call in calls] == ["Макрос CODE", "Макрос code"]


def test_exact_version(chat):
    """Do not support a request for 2.1 using only 2.0."""
    client, docs, calls = chat
    docs.import_documents([doc("ips", "Wialon IPS версии 2.0")], if_empty=False)
    assert (
        client.post("/api/ask", json={"question": "Wialon IPS 2.1"}).json()["status"] == "no_answer"
    )
    assert not calls


def test_single_source_budget_keeps_linked_primary_in_http_response(chat):
    client, docs, calls = chat
    guide = doc("guide", "Protocol v.2.0")
    guide.chunks[0].locator = "#/texts/0"
    guide.chunks[0].page = 1
    guide.chunks.append(
        IndexedChunk(
            text="Login password code 01",
            section="Protocol v.2.0 / Login",
            page=2,
            locator="#/texts/1",
            context_refs=["#/texts/0"],
        )
    )
    docs.import_documents([guide], if_empty=False)
    response = client.post("/api/ask", json={"question": "Login password code 2.0", "top_k": 1})
    assert response.status_code == 200 and response.json()["status"] == "ok"
    assert len(response.json()["sources"]) == 1
    assert response.json()["sources"][0]["page"] == 2
    assert "code 01" in calls[0]["fragments"][0]["text"]


def test_long_evidence(chat):
    """Match and excerpt must identify the same passage."""
    client, docs, calls = chat
    docs.import_documents([doc("long", "строка " * 600 + "альбатрос")], if_empty=False)
    answer = client.post("/api/ask", json={"question": "альбатрос"}).json()
    assert "альбатрос" in calls[0]["fragments"][0]["text"]
    assert "альбатрос" in answer["sources"][0]["snippet"]


def test_markdown_headings_remain_searchable(chat):
    """A heading can carry the entire meaning of a short Markdown document."""
    client, docs, _ = chat
    response = client.post("/api/documents", files={"file": ("note.md", "# Калибровка")})
    assert response.status_code == 202
    assert docs.get(response.json()["doc_id"])["status"] == "indexed"
    assert client.get("/api/search", params={"q": "Калибровка"}).json()["items"]


def test_exact_version_is_not_lost_to_section_limit(chat):
    client, docs, _ = chat
    manual = doc("manual", "Wialon IPS 1.0")
    manual.chunks.extend(
        [
            IndexedChunk(text="Wialon IPS 2.1"),
            IndexedChunk(text="Wialon IPS version 2.0 extra words in same section"),
        ]
    )
    docs.import_documents([manual], if_empty=False)
    answer = client.post("/api/ask", json={"question": "Wialon IPS 2.0"}).json()
    assert answer["status"] == "ok"
    assert "2.0" in answer["sources"][0]["snippet"]


def test_cyrillic_commands_preserve_case(chat):
    client, docs, calls = chat
    docs.import_documents([doc("cmd", "Команда СТАТУС")], if_empty=False)
    for question in ("СТАТУС", "статус"):
        client.post("/api/ask", json={"question": question})
    assert len(calls) == 2
