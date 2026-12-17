"""Apply a validated snapshot within one caller-controlled transaction."""

from collections.abc import Callable, Sequence
from contextlib import AbstractContextManager
from typing import Protocol

from app.application.errors import ApplicationError
from app.domain.documents import corpus


class DocumentIdentity(Protocol):
    """Minimum metadata required to prevent duplicate documents."""

    @property
    def id(self) -> str: ...


class Publication[T](Protocol):
    """Write side bound to one transaction and one corpus."""

    def populated(self) -> bool: ...
    def upsert(self, document: T) -> None: ...
    def retire_missing(self, active: set[str]) -> None: ...


def publish_batch[T: DocumentIdentity](
    documents: Sequence[T],
    unit: Callable[[], AbstractContextManager[Publication[T]]],
    *,
    corpus_id: str,
    if_empty: bool,
    mirror: bool,
) -> int:
    """Commit a complete snapshot or leave the previous version intact."""
    corpus(corpus_id)
    active = {doc.id for doc in documents}
    if not active or len(active) != len(documents):
        raise ValueError("Empty batch or duplicate document ID")
    with unit() as tx:
        if if_empty and tx.populated():
            return 0
        for document in documents:
            tx.upsert(document)
        if mirror:
            tx.retire_missing(active)
    return len(active)


class BadUpload(ApplicationError):
    """Upload failed a transport-independent validation rule."""

    code = "BAD_REQUEST"


MAX_FILE_SIZE = 10 * 1024 * 1024


def validate_upload(filename: str, raw: bytes) -> None:
    """Reject unsupported and empty files before queueing work."""
    from pathlib import PurePosixPath

    extension = PurePosixPath(filename).suffix.lower()
    if extension not in {".md", ".txt", ".pdf"} or len(filename) > 250:
        raise BadUpload("Загрузите PDF с текстовым слоем, Markdown или TXT.")
    if not raw or len(raw) > MAX_FILE_SIZE:
        raise BadUpload("Размер файла должен быть от 1 байта до 10 МиБ.")
    if extension != ".pdf":
        try:
            text = raw.decode("utf-8-sig")
        except UnicodeDecodeError as error:
            raise BadUpload("Текстовый файл должен быть в UTF-8.") from error
        if not text.strip():
            raise BadUpload("Файл не содержит текста.")
