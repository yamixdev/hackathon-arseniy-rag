"""Check the evidence delivered by the shared scenario with a temporary FTS index."""

import asyncio
from pathlib import Path

import pytest

from app.application.answering import AnswerQuestion
from app.application.models import AskCommand
from app.domain.access import VisibilityId
from app.infrastructure.index_models import IndexedChunk, IndexedDocument
from app.infrastructure.persistence.sqlite.database import Database
from app.infrastructure.persistence.sqlite.documents import Documents
from app.infrastructure.persistence.sqlite.knowledge import Knowledge, terms


def document(name: str, *texts: str, company: VisibilityId = "shared") -> IndexedDocument:
    """Create one searchable source, preserving duplicates and input order."""
    return IndexedDocument(
        id=name,
        title=name,
        source_path=name,
        visibility=[company],
        chunks=[IndexedChunk(text=text) for text in texts],
    )


def scenario(tmp_path: Path, *documents: IndexedDocument) -> AnswerQuestion:
    """Publish a temporary corpus and use the offline answer path."""
    db = Database(tmp_path / "knowledge.db")
    db.initialize()
    Documents(db).import_documents(list(documents), if_empty=False)
    return AnswerQuestion(Knowledge(db), tokenize=terms)


@pytest.mark.parametrize("limit", [1, 2, 8])
def test_ambiguity_precedes_context_limit(tmp_path: Path, limit: int) -> None:
    """Limiting sources must not silently choose a company."""
    service = scenario(
        tmp_path,
        document("a", "Тариф Альфа 500", company="mielta"),
        document("b", "Тариф Альфа 600", company="smartagro"),
    )
    reply = asyncio.run(service.answer(AskCommand("Тариф Альфа", top_k=limit)))
    assert reply.status == "clarification"
    assert {o.id for o in reply.options or []} == {"mielta", "smartagro"}


@pytest.mark.parametrize(
    "requested,decoy", [("2.0", "12.0"), ("2.0", "2.0.1"), ("12.0", "112.0"), ("2.0.1", "2.0.11")]
)
def test_exact_version_survives_crop(tmp_path: Path, requested: str, decoy: str) -> None:
    """The displayed snippet and the answer both retain the exact requested value."""
    text = f"Wialon IPS {decoy} " + "filler " * 600 + f"обновление {requested}"
    service = scenario(tmp_path, document("guide", text))
    reply = asyncio.run(service.answer(AskCommand(f"Wialon IPS {requested}")))
    assert reply.status == "ok"
    assert f"обновление {requested}" in reply.answer_md
    assert f"обновление {requested}" in reply.sources[0].snippet


def test_duplicates_do_not_consume_the_candidate_window(tmp_path: Path) -> None:
    """A long tail of duplicate near matches must not hide an exact one."""
    duplicates = ["Wialon IPS 2 0 alpha"] * 50
    guide = document("guide", *duplicates, "Wialon IPS 2.0 " + "notes " * 100)
    reply = asyncio.run(scenario(tmp_path, guide).answer(AskCommand("Wialon IPS 2.0")))
    assert reply.status == "ok"
    assert "Wialon IPS 2.0" in reply.sources[0].snippet


def test_incomplete_version_comparison_is_not_an_answer(tmp_path: Path) -> None:
    """Evidence about 3.0 alone cannot answer a comparison against 4.0."""
    guide = document("guide", "Протокол версии 3.0")
    question = AskCommand("Сравните протокол версии 3.0 и 4.0")
    reply = asyncio.run(scenario(tmp_path, guide).answer(question))
    assert reply.status == "no_answer"
    assert not reply.sources


def test_comparison_reserves_room_for_each_requested_version(tmp_path: Path) -> None:
    """A second passage about the first version should not displace the other one."""
    guide = document(
        "guide",
        "Протокол версии 3.0",
        "Протокол версии 3.0 beta",
        "Протокол версии 4.0 " + "notes " * 100,
        "Протокол версии 4.0 " + "extra " * 100,
    )
    question = AskCommand("Сравните протокол версии 3.0 и 4.0", top_k=2)
    reply = asyncio.run(scenario(tmp_path, guide).answer(question))
    assert reply.status == "ok"
    assert "3.0" in reply.answer_md and "4.0" in reply.answer_md


def test_exact_version_can_be_supplied_by_source_metadata(tmp_path: Path):
    """The final provider context includes its document title and section."""
    runner = scenario(tmp_path, document("Manual 2.0", "Sensor calibration standard"))
    answer = asyncio.run(runner.answer(AskCommand("Sensor calibration standard 2.0")))
    assert answer.status == "ok"
    assert answer.sources[0].doc_title == "Manual 2.0"
