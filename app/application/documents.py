"""Apply a validated snapshot within one caller-controlled transaction."""

from collections.abc import Callable, Sequence
from contextlib import AbstractContextManager
from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import Protocol

from app.application.errors import ApplicationError
from app.domain.documents import corpus


class DocumentIdentity(Protocol):
    """Minimum metadata required to prevent duplicate documents."""

    @property
    def id(self) -> str:
        """Return the stable logical identity within its corpus."""
        ...


class Publication[T](Protocol):
    """Write side bound to one transaction and one corpus."""

    def populated(self) -> bool:
        """Report whether the target corpus already contains a publication."""
        ...

    def upsert(self, document: T) -> None:
        """Publish one validated document within the caller's transaction."""
        ...

    def retire_missing(self, active: set[str]) -> None:
        """Hide sources absent from this complete folder snapshot."""
        ...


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


TEXT_FORMATS = frozenset({".md", ".txt"})
UPLOAD_FORMATS = TEXT_FORMATS | {".pdf"}


@dataclass(frozen=True)
class UploadPolicy:
    """Channel capabilities configured at composition, independent of parser implementation."""

    formats: frozenset[str] = UPLOAD_FORMATS
    text_formats: frozenset[str] = TEXT_FORMATS

    def validate(self, filename: str, raw: bytes) -> None:
        """Reject unsupported, empty and incorrectly encoded uploads."""
        extension = PurePosixPath(filename).suffix.lower()
        if extension not in self.formats or len(filename) > 250:
            raise BadUpload("Загрузите PDF с текстовым слоем, Markdown или TXT.")
        if not raw or len(raw) > MAX_FILE_SIZE:
            raise BadUpload("Размер файла должен быть от 1 байта до 10 МиБ.")
        if extension in self.text_formats:
            try:
                text = raw.decode("utf-8-sig")
            except UnicodeDecodeError as error:
                raise BadUpload("Текстовый файл должен быть в UTF-8.") from error
            if not text.strip():
                raise BadUpload("Файл не содержит текста.")


DEFAULT_UPLOAD_POLICY = UploadPolicy()


def validate_upload(filename: str, raw: bytes) -> None:
    """Preserve the default public upload contract."""
    DEFAULT_UPLOAD_POLICY.validate(filename, raw)
