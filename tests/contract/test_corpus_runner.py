"""Verify that evaluation uses the production path with question-only provider input."""

import asyncio
import json

import httpx
import pytest
from pydantic import SecretStr

from app.bootstrap.config import Settings
from app.infrastructure.index_models import IndexedChunk, IndexedDocument
from app.infrastructure.persistence.sqlite.database import Database
from app.infrastructure.persistence.sqlite.documents import Documents
from scripts import evaluate_corpus
from scripts.summarize_evaluation import locations, summarize, text_digest


def test_real_pipeline_runner_records_sources_and_timing_without_gold(tmp_path, monkeypatch):
    database = Database(tmp_path / "corpus.db")
    database.initialize()
    Documents(database).import_documents(
        [
            IndexedDocument(
                id="aurora",
                title="Aurora",
                source_path="aurora.pdf",
                visibility=["shared"],
                chunks=[IndexedChunk(text="Скорость интерфейса 4800 бод.", page=2)],
            )
        ],
        if_empty=False,
    )
    settings = Settings(
        _env_file=None,
        llm_mode="real",
        llm_model="test-model",
        llm_base_url="https://provider.invalid/v1",
        llm_api_key=SecretStr("test-secret"),
    )
    calls = []

    def provider(request):
        payload = json.loads(request.content)
        calls.append(payload)
        draft = {"answer": "4800 бод [1]", "used": [1], "confidence": "high", "missing": False}
        return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps(draft)}}]})

    original_client = httpx.AsyncClient
    monkeypatch.setattr(evaluate_corpus, "Settings", lambda: settings)
    monkeypatch.setattr(
        evaluate_corpus.httpx,
        "AsyncClient",
        lambda **kwargs: original_client(transport=httpx.MockTransport(provider), **kwargs),
    )
    questions = tmp_path / "questions.jsonl"
    questions.write_text(
        json.dumps({"id": "one", "question": "Aurora скорость", "gold": "never-send-this"}),
        encoding="utf-8",
    )
    output = tmp_path / "results.jsonl"
    traces = tmp_path / "traces.jsonl"
    asyncio.run(evaluate_corpus.run(database.path, questions, output, traces))
    assert len(calls) == 1
    assert "never-send-this" not in json.dumps(calls)
    result = json.loads(output.read_text(encoding="utf-8"))
    assert result["answer"]["status"] == "ok"
    assert result["answer"]["sources"][0]["doc_id"] == "aurora"
    assert result["answer"]["sources"][0]["page"] == 2
    assert result["duration_ms"] >= 0
    assert {event["event"] for event in result["events"]} == {
        "retrieval",
        "generation_finished",
    }
    metadata = json.loads(output.with_suffix(".metadata.json").read_text(encoding="utf-8"))
    assert metadata["model"] == "test-model"
    assert metadata["cache_enabled"] is False and metadata["retries"] == 0
    assert "test-secret" not in output.read_text(encoding="utf-8")
    assert "test-secret" not in traces.read_text(encoding="utf-8")


def test_location_metrics_require_all_sources_for_a_comparison():
    gold = [
        {
            "expected_status": "ok",
            "sources": [{"document": "a", "page": 2}, {"document": "b", "page": 4}],
        }
    ]
    runs = [
        {
            "candidates": [{"doc_id": "first", "page": 2}],
            "evidence": [],
            "answer": {"sources": []},
        }
    ]
    result = locations(
        gold, runs, {"a": {"doc_id": "first"}, "b": {"doc_id": "second"}}, "candidates_at_8"
    )
    assert result["any_question_hit"] == 1
    assert result["all_question_locations_hit"] == 0
    assert result["matched_locations"] == 1
    assert result["expected_locations"] == 2


def test_summary_rejects_stale_reviews_and_accepts_git_line_endings(tmp_path):
    first = tmp_path / "first.jsonl"
    second = tmp_path / "second.jsonl"
    first.write_bytes(b'{"id":"one"}\n')
    second.write_bytes(b'{"id":"one"}\r\n')
    assert text_digest(first) == text_digest(second)
    second.write_bytes(b'{"id":"two"}\r\n')
    assert text_digest(first) != text_digest(second)
    gold = [{"id": "new-question"}]
    run = [{"id": "new-question"}]
    review = [{"id": "old-question"}]
    with pytest.raises(ValueError, match="identifiers"):
        summarize(gold, run, review, {})
