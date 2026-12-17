import logging
from io import BytesIO
from pathlib import PurePosixPath
from sqlite3 import Error as SQLiteError
from threading import Lock
from typing import Annotated, Literal
from uuid import uuid4

from fastapi import APIRouter, BackgroundTasks, File, Form, Query, Request, UploadFile
from pypdf import PdfReader
from pypdf.errors import PyPdfError

from app.db.documents import Documents, text_chunks
from app.domain.access import parse_visibility
from app.presentation.errors import ApiError
from app.schemas.ask import CompanyId, CorpusId
from app.schemas.documents import DocumentType

router = APIRouter(prefix="/api", tags=["documents"])
logger = logging.getLogger(__name__)
MAX_FILE_SIZE = 10 * 1024 * 1024
MAX_PDF_PAGES = 500
MAX_PDF_TEXT = 2_000_000


class ReindexTask:
    def __init__(self) -> None:
        self.lock = Lock()
        self.id: str | None = None
        self.status: Literal["started", "completed", "error"] | None = None

    def start(self) -> dict:
        with self.lock:
            if self.status == "started":
                raise ApiError(409, "REINDEX_IN_PROGRESS", "Переиндексация уже запущена.")
            self.id = uuid4().hex
            self.status = "started"
            return {"task_id": self.id, "status": self.status}

    def get(self, task_id: str) -> dict:
        with self.lock:
            if task_id != self.id:
                raise ApiError(404, "NOT_FOUND", "Задача переиндексации не найдена.")
            return {"task_id": self.id, "status": self.status}

    def run(self, documents: Documents) -> None:
        try:
            documents.rebuild_search()
        except SQLiteError as error:
            logger.error("FTS rebuild failed (%s)", type(error).__name__)
            status = "error"
        else:
            status = "completed"
        with self.lock:
            self.status = status


def _index_upload(documents: Documents, doc_id: str, text: str | None, raw: bytes) -> None:
    try:
        if text is not None:
            chunks = text_chunks(text)
            pages = None
        else:
            reader = PdfReader(BytesIO(raw))
            pages = len(reader.pages)
            if pages > MAX_PDF_PAGES:
                raise ValueError("Too many PDF pages")
            chunks = []
            text_size = 0
            for number, page in enumerate(reader.pages, 1):
                page_text = page.extract_text()
                text_size += len(page_text)
                if text_size > MAX_PDF_TEXT:
                    raise ValueError("PDF text limit exceeded")
                chunks.extend(text_chunks(page_text, page=number))
        if not chunks:
            raise ValueError("Document has no text to index")
        documents.finish_upload(doc_id, chunks, pages)
    except (PyPdfError, SQLiteError, ValueError, TypeError) as error:
        logger.warning("Document indexing failed (%s)", type(error).__name__)
        documents.fail_upload(doc_id)


@router.get("/documents")
def list_documents(
    request: Request,
    corpus_id: CorpusId = "default",
    company: CompanyId | None = None,
    doc_type: DocumentType | None = None,
    q: Annotated[str | None, Query(max_length=200)] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0, le=1_000_000_000)] = 0,
) -> dict:
    return request.app.state.documents.list_documents(
        company, doc_type, q, limit, offset, corpus_id
    )


@router.get("/documents/{doc_id}")
def get_document(doc_id: str, request: Request, corpus_id: CorpusId = "default") -> dict:
    result = request.app.state.documents.get(doc_id, corpus_id)
    if result is None:
        raise ApiError(404, "NOT_FOUND", "Документ не найден.")
    return result


@router.post("/documents", status_code=202)
def upload_document(
    request: Request,
    tasks: BackgroundTasks,
    file: Annotated[UploadFile, File()],
    visibility: Annotated[str, Form(max_length=250)] = "shared",
) -> dict:
    filename = PurePosixPath((file.filename or "").replace("\\", "/")).name
    extension = PurePosixPath(filename).suffix.lower()
    if extension not in {".md", ".txt", ".pdf"} or len(filename) > 250:
        raise ApiError(400, "BAD_REQUEST", "Загрузите PDF с текстовым слоем, Markdown или TXT.")
    try:
        company_ids = parse_visibility(visibility)
    except ValueError as exc:
        raise ApiError(400, "BAD_REQUEST", "Проверьте список компаний в поле visibility.") from exc
    raw = file.file.read(MAX_FILE_SIZE + 1)
    if not raw or len(raw) > MAX_FILE_SIZE:
        raise ApiError(400, "BAD_REQUEST", "Размер файла должен быть от 1 байта до 10 МиБ.")
    text = None
    if extension != ".pdf":
        try:
            text = raw.decode("utf-8-sig")
        except UnicodeDecodeError as error:
            raise ApiError(400, "BAD_REQUEST", "Текстовый файл должен быть в UTF-8.") from error
        if not text.strip():
            raise ApiError(400, "BAD_REQUEST", "Файл не содержит текста.")
    documents = request.app.state.documents
    doc_id = uuid4().hex
    documents.queue_upload(doc_id, filename, company_ids)
    tasks.add_task(_index_upload, documents, doc_id, text, raw)
    return {"doc_id": doc_id, "status": "indexing"}


@router.delete("/documents/{doc_id}", status_code=204)
def delete_document(doc_id: str, request: Request, corpus_id: CorpusId = "default") -> None:
    if not request.app.state.documents.delete(doc_id, corpus_id):
        raise ApiError(404, "NOT_FOUND", "Документ не найден.")


@router.post("/reindex", status_code=202)
def reindex(request: Request, tasks: BackgroundTasks) -> dict:
    job = request.app.state.reindex
    state = job.start()
    tasks.add_task(job.run, request.app.state.documents)
    return state


@router.get("/reindex/{task_id}")
def reindex_status(task_id: str, request: Request) -> dict:
    return request.app.state.reindex.get(task_id)


@router.post("/documents/{doc_id}/restore", status_code=204)
def restore(doc_id: str, request: Request, corpus_id: CorpusId = "default") -> None:
    """Restore a soft-deleted document without re-indexing it."""
    if not request.app.state.documents.restore(doc_id, corpus_id):
        raise ApiError(404, "NOT_FOUND", "Удалённый документ не найден.")
