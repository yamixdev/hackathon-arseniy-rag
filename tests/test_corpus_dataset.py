import hashlib
import json
import unicodedata
from pathlib import Path

import pytest
from pypdf import PdfReader

ROOT = Path(__file__).resolve().parents[1]
DATASET = ROOT / "examples" / "evaluation" / "corpus-v1"
CATALOG = json.loads((DATASET / "corpus.json").read_text(encoding="utf-8"))
GOLD = [
    json.loads(line) for line in (DATASET / "gold.jsonl").read_text(encoding="utf-8").splitlines()
]


def normalize(text):
    return " ".join(unicodedata.normalize("NFKC", text).split())


def test_questions_match_gold_without_leaking_answers():
    questions = [
        json.loads(line)
        for line in (DATASET / "questions.jsonl").read_text(encoding="utf-8").splitlines()
    ]
    assert len(questions) == len(GOLD) == 40
    assert questions == [{"id": row["id"], "question": row["question"]} for row in GOLD]
    assert len({row["id"] for row in GOLD}) == 40
    assert len({row["question"] for row in GOLD}) == 40


def test_gold_has_complete_fact_and_source_references():
    documents = CATALOG["documents"]
    assert len(documents) == 5
    assert sum(row["expected_status"] == "ok" for row in GOLD) == 36
    assert sum(row["expected_status"] == "no_answer" for row in GOLD) == 4
    for row in GOLD:
        assert row["expected_answer"].strip()
        assert row["category"].strip()
        if row["expected_status"] == "no_answer":
            assert row["sources"] == row["required_facts"] == []
            assert row["abstention_reason"].strip()
            assert set(row["checked_documents"]) == set(documents)
            continue
        assert row["expected_status"] == "ok"
        sources = {source["id"]: source for source in row["sources"]}
        assert len(sources) == len(row["sources"]) > 0
        assert row["required_facts"]
        used_sources = set()
        for fact in row["required_facts"]:
            assert fact["text"].strip() and fact["source_ids"]
            assert set(fact["source_ids"]) <= sources.keys()
            used_sources.update(fact["source_ids"])
        assert used_sources == sources.keys()
        for source in sources.values():
            doc = documents[source["document"]]
            assert type(source["page"]) is int
            assert 1 <= source["page"] <= doc["page_count"]
            assert source["page"] not in doc["blank_pages"]
            assert source["printed_page"] == doc["printed_pages"][str(source["page"])]
            assert source["locator"].strip() and source["evidence_spans"]
            assert all(span.strip() for span in source["evidence_spans"])


@pytest.mark.parametrize("document", sorted(CATALOG["documents"]))
def test_evidence_matches_exact_local_pdf_revision(document):
    metadata = CATALOG["documents"][document]
    path = ROOT / metadata["source_path"]
    if not path.is_file():
        pytest.skip("Source PDFs are local and excluded from Git")
    assert hashlib.sha256(path.read_bytes()).hexdigest() == metadata["sha256"]
    relative = path.relative_to(ROOT / "docs_source").as_posix()
    assert metadata["doc_id"] == "kb-" + hashlib.sha256(relative.encode()).hexdigest()[:20]
    reader = PdfReader(path)
    assert len(reader.pages) == metadata["page_count"]
    pages = [normalize(page.extract_text() or "") for page in reader.pages]
    for row in GOLD:
        for source in row["sources"]:
            if source["document"] != document:
                continue
            for span in source["evidence_spans"]:
                assert normalize(span) in pages[source["page"] - 1], (
                    row["id"],
                    source["page"],
                    span,
                )
