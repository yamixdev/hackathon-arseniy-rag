"""Answering without an HTTP server, database, or model."""

import asyncio

from app.application.answering import AnswerQuestion
from app.application.models import AskCommand
from app.domain.evidence import Fragment


class Manual:
    """One already authorized search hit."""

    def stats(self, corpus_id="default", *, as_of=None):
        """Expose the same empty-index contract as production retrieval."""
        return {"documents": 1, "chunks": 1, "stored_chunks": 1, "indexed_at": None}

    def search(self, query, company, k, *, scope, as_of):
        return [
            Fragment(
                1, "doc", "Manual", "shared", "manual", 1, None, "Питание 12 В", 1, 1, ("shared",)
            )
        ]


def test_excerpt_without_provider():
    """Use the verified source in offline mode."""
    service = AnswerQuestion(Manual(), tokenize=str.split)
    result = asyncio.run(service.answer(AskCommand("Питание")))
    assert result.status == "ok"
    assert result.sources[0].page == 1
    assert "12 В" in result.answer_md


def test_metrics_do_not_confuse_valid_ids_and_supported_numbers():
    from app.application.metrics import Reference, Trace, unsupported_numbers
    from app.application.models import Generation
    from app.application.validation import render
    from app.domain.evidence import EvidenceSet

    hits = Manual().search("", None, 8, scope=None, as_of=None)
    evidence = EvidenceSet(tuple(hits))
    answer = render(Generation("Питание 550 В с 01.02.2025 [1]", [1], "high", False), hits)
    trace = Trace()
    trace.record(hits, evidence)
    assert trace.evaluate(answer, Reference("doc", (1,)))["citation_hit"]
    assert trace.evaluate(answer, Reference("other"))["rank"] is None
    assert not trace.evaluate(answer, Reference(None))["refusal"]
    assert unsupported_numbers(answer, evidence) == {"550", "01.02.2025"}
