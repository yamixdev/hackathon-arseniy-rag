"""Catalog operations with transport-independent errors and repository boundaries."""

from typing import Protocol

from app.application.errors import ApplicationError


class DocumentNotFound(ApplicationError):
    """The document does not exist in the visible catalog."""

    code = "NOT_FOUND"


class CatalogReader(Protocol):
    """Read only the fields required by catalog clients."""

    def list_documents(
        self,
        company: str | None,
        doc_type: str | None,
        q: str | None,
        limit: int,
        offset: int,
        corpus_id: str = "default",
    ) -> dict:
        """Read one bounded page under the caller's catalog filters."""
        ...

    def get(self, doc_id: str, corpus_id: str = "default") -> dict | None:
        """Read the visible record or return no result."""
        ...


class DocumentLifecycle(Protocol):
    """Change reversible visibility without exposing physical storage."""

    def delete(self, doc_id: str, corpus_id: str = "default") -> bool:
        """Hide a document reversibly and report whether it existed."""
        ...

    def restore(self, doc_id: str, corpus_id: str = "default") -> bool:
        """Restore a hidden record without rebuilding its contents."""
        ...


class Catalog:
    """Apply document operations through the smallest required repository contracts."""

    def __init__(self, reader: CatalogReader, lifecycle: DocumentLifecycle) -> None:
        """Bind separate catalogue queries and document lifecycle operations."""
        self.reader = reader
        self.lifecycle = lifecycle

    def list_documents(
        self,
        company: str | None,
        doc_type: str | None,
        q: str | None,
        limit: int,
        offset: int,
        corpus_id: str = "default",
    ) -> dict:
        """Return one bounded page of visible catalog records."""
        return self.reader.list_documents(company, doc_type, q, limit, offset, corpus_id)

    def get(self, doc_id: str, corpus_id: str = "default") -> dict:
        """Load a visible document or raise a stable application error."""
        result = self.reader.get(doc_id, corpus_id)
        if result is None:
            raise DocumentNotFound("Документ не найден.")
        return result

    def delete(self, doc_id: str, corpus_id: str = "default") -> None:
        """Hide a document without deleting its original."""
        if not self.lifecycle.delete(doc_id, corpus_id):
            raise DocumentNotFound("Документ не найден.")

    def restore(self, doc_id: str, corpus_id: str = "default") -> None:
        """Restore a previously hidden document."""
        if not self.lifecycle.restore(doc_id, corpus_id):
            raise DocumentNotFound("Удалённый документ не найден.")
