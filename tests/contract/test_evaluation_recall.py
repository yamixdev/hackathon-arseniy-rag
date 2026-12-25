"""Protect source context and recall failures found by the real corpus evaluation."""

import asyncio

from app.application.answering import AnswerQuestion
from app.application.models import AskCommand
from app.application.retrieval import LexicalReranker
from app.domain.evidence import focus
from app.infrastructure.index_models import IndexedChunk, IndexedDocument
from app.infrastructure.parsing.index_export import split_table
from app.infrastructure.persistence.sqlite.database import Database
from app.infrastructure.persistence.sqlite.documents import Documents
from app.infrastructure.persistence.sqlite.knowledge import Knowledge, terms


def test_short_multi_fact_passage_keeps_earlier_facts():
    text = "Батарея съемная. " + "Описание прибора. " * 30 + "Напряжение питания 3 В."
    assert 300 < len(text) < 3600
    assert focus(text, "Каково напряжение питания прибора?") == text


def test_table_padding_does_not_split_related_rows():
    text = "\n".join(
        f"| {left:<100} | {right:<100} |"
        for left, right in [
            ("Параметр", "Значение"),
            ("-" * 100, "-" * 100),
            ("Скорость", "4800 бод"),
            ("Формат", "8n1"),
            ("Команда", r"a\|b"),
            ("Строка", "--------"),
        ]
    )
    parts = split_table(text, 200)
    assert len(parts) == 1
    assert "4800 бод" in parts[0] and "8n1" in parts[0]
    assert r"a\|b" in parts[0]
    assert "--------" in parts[0]
    assert len(parts[0]) <= 200


def test_rare_body_terms_outrank_repeated_protocol_headers(tmp_path):
    database = Database(tmp_path / "rank.db")
    database.initialize()
    docs = [
        IndexedDocument(
            id=str(number),
            title="Protocol",
            source_path=f"{number}.pdf",
            visibility=["shared"],
            chunks=[IndexedChunk(text=text)],
        )
        for number, text in enumerate(
            ["protocol packet header"] * 8 + ["temperature resistance calibration value"]
        )
    ]
    Documents(database).import_documents(docs, if_empty=False)
    hits = Knowledge(database).search("protocol packet header temperature resistance", k=50)
    hits.sort(key=lambda hit: "temperature" in hit.text)
    ranked = LexicalReranker(terms).rank("protocol packet header temperature resistance", hits)
    assert ranked[0].text == "temperature resistance calibration value"


def test_named_device_in_document_title_counts_towards_coverage(tmp_path):
    database = Database(tmp_path / "recall.db")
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
    store = Knowledge(database)
    query = "Aurora скорость формат"
    hits = store.search(query)
    assert hits[0].coverage == 2 / 3
    answer = asyncio.run(AnswerQuestion(store, tokenize=terms).answer(AskCommand(query)))
    assert answer.status == "ok"
    assert answer.sources[0].doc_id == "aurora"
