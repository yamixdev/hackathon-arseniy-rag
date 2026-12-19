"""HTTP endpoints for the document catalog and background work."""

from pathlib import PurePosixPath
from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, File, Form, Query, Request, UploadFile

from app.application.documents import MAX_FILE_SIZE
from app.domain.access import parse_visibility
from app.domain.documents import DocumentType
from app.presentation.errors import ApiError
from app.presentation.schemas.ask import CompanyId, CorpusId

router = APIRouter(prefix="/api", tags=["documents"])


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
    """Filter and paginate a single corpus."""
    return request.app.state.documents.list_documents(
        company, doc_type, q, limit, offset, corpus_id
    )


@router.get("/documents/{doc_id}")
def get_document(doc_id: str, request: Request, corpus_id: CorpusId = "default") -> dict:
    """Read a visible document and its sections."""
    result = request.app.state.documents.get(doc_id, corpus_id)
    if result is None:
        raise ApiError(404, "NOT_FOUND", "Документ не найден.")
    return result


@router.post("/documents", status_code=202)
def upload_document(
    request: Request,
    tasks: BackgroundTasks,
    file: Annotated[UploadFile, File()],
    corpus_id: CorpusId = "default",
    owner: CompanyId | None = None,
    visibility: Annotated[str, Form(max_length=250)] = "shared",
) -> dict:
    """Bound the multipart body before scheduling ingestion."""
    filename = PurePosixPath((file.filename or "").replace("\\", "/")).name
    try:
        company_ids = parse_visibility(visibility)
    except ValueError as exc:
        raise ApiError(400, "BAD_REQUEST", "Проверьте список компаний в поле visibility.") from exc
    raw = file.file.read(MAX_FILE_SIZE + 1)
    jobs = request.app.state.jobs
    doc_id = jobs.upload(filename, raw, company_ids, corpus_id, owner)
    tasks.add_task(jobs.run, doc_id)
    return {"doc_id": doc_id, "status": "indexing"}


@router.delete("/documents/{doc_id}", status_code=204)
def delete_document(doc_id: str, request: Request, corpus_id: CorpusId = "default") -> None:
    """Soft-delete a document in the selected corpus."""
    if not request.app.state.documents.delete(doc_id, corpus_id):
        raise ApiError(404, "NOT_FOUND", "Документ не найден.")


@router.post("/reindex", status_code=202)
def reindex(request: Request, tasks: BackgroundTasks) -> dict:
    """Schedule an exclusive rebuild of the full-text index."""
    job = request.app.state.jobs
    state = job.reindex()
    tasks.add_task(job.run, state["task_id"])
    return state


@router.get("/reindex/{task_id}")
def reindex_status(task_id: str, request: Request) -> dict:
    """Read the state of a rebuild by its public task ID."""
    return request.app.state.jobs.get(task_id)


@router.post("/documents/{doc_id}/restore", status_code=204)
def restore(doc_id: str, request: Request, corpus_id: CorpusId = "default") -> None:
    """Restore a soft-deleted document without re-indexing it."""
    if not request.app.state.documents.restore(doc_id, corpus_id):
        raise ApiError(404, "NOT_FOUND", "Удалённый документ не найден.")
