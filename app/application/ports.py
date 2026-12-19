"""Narrow boundaries consumed by the answer scenario."""

from datetime import date
from typing import Protocol

from app.application.models import Answer, Generation
from app.domain.access import SearchScope
from app.domain.evidence import EvidenceSet, Fragment


class Retriever(Protocol):
    """Search within a server-authorized corpus."""

    def search(
        self, query: str, company: str | None, k: int, *, scope: SearchScope, as_of: date | None
    ) -> list[Fragment]: ...
    def stats(self, corpus_id: str = "default", *, as_of: date | None = None) -> dict: ...


class Reranker(Protocol):
    """Reorder existing candidates without broadening access."""

    def rank(self, question: str, hits: list[Fragment]) -> list[Fragment]: ...


class Generator(Protocol):
    """Generate an answer using only the supplied evidence."""

    async def generate(
        self,
        question: str,
        company: str | None,
        history: list[str],
        evidence: EvidenceSet,
        *,
        evaluation: bool,
    ) -> Generation: ...


class AnswerCache(Protocol):
    """Keep persistence and serialization outside the application."""

    def get(self, key: str) -> Answer | None: ...
    def put(self, key: str, value: Answer) -> None: ...
