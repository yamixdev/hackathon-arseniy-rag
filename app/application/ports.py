"""Narrow boundaries consumed by the answer scenario."""

from datetime import date
from typing import Protocol, TypedDict

from app.application.models import Answer, AskCommand, Generation
from app.domain.access import SearchScope
from app.domain.evidence import EvidenceSet, Fragment


class IndexStats(TypedDict):
    """Public readiness counters with a distinct physical storage count."""

    documents: int
    chunks: int
    stored_chunks: int
    indexed_at: str | None


class Answerer(Protocol):
    """The one answer operation reused by interactive and batch clients."""

    async def answer(self, request: AskCommand, *, evaluation: bool = False) -> Answer:
        """Resolve one question using the shared evidence and generation policy."""
        ...


class Retriever(Protocol):
    """Search within a server-authorized corpus."""

    def search(
        self, query: str, company: str | None, k: int, *, scope: SearchScope, as_of: date | None
    ) -> list[Fragment]:
        """Return ranked, authorized candidates for the effective date."""
        ...

    def stats(self, corpus_id: str = "default", *, as_of: date | None = None) -> IndexStats:
        """Read effective availability separately from physical storage counts."""
        ...


class Reranker(Protocol):
    """Reorder existing candidates without broadening access."""

    def rank(self, question: str, hits: list[Fragment]) -> list[Fragment]:
        """Reorder candidates without changing their identity or access scope."""
        ...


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
    ) -> Generation:
        """Produce a structured draft using only the supplied evidence."""
        ...


class AnswerCache(Protocol):
    """Keep persistence and serialization outside the application."""

    def get(self, key: str) -> Answer | None:
        """Read the visible record or return no result."""
        ...

    def put(self, key: str, value: Answer) -> None:
        """Persist a validated answer with the supplied cache identity."""
        ...
