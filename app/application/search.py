"""Read search results and index readiness through an application boundary."""

from datetime import date

from app.application.errors import IndexNotReady, InvalidQuestion
from app.application.ports import Retriever
from app.domain.access import SearchScope
from app.domain.evidence import Fragment


class Search:
    """Keep API error policy out of retrieval adapters."""

    def __init__(self, retriever: Retriever) -> None:
        """Bind a retriever without exposing storage details to presentation."""
        self.retriever = retriever

    def search(
        self, question: str, company: str | None, limit: int, scope: SearchScope, as_of: date | None
    ) -> list[Fragment]:
        """Resolve a bounded query using the caller's trusted scope."""
        if not question.strip():
            raise InvalidQuestion("Введите запрос для поиска.")
        hits = self.retriever.search(question, company, limit, scope=scope, as_of=as_of)
        if not hits and not self.retriever.stats(scope.corpus_id, as_of=as_of)["chunks"]:
            raise IndexNotReady("Загрузите индекс базы знаний или запустите демо.")
        return hits
