"""Answering without an HTTP server, database, or model."""

import asyncio

from app.application.answering import AnswerQuestion
from app.application.models import AskCommand
from app.domain.evidence import Fragment


class Manual:
    """One already authorized search hit."""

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
