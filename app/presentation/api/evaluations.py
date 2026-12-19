"""Accept question files and serialize competition results."""

import json
from dataclasses import asdict
from datetime import date, datetime
from pathlib import PurePosixPath
from typing import Annotated
from urllib.parse import quote

from fastapi import APIRouter, BackgroundTasks, File, Request, UploadFile
from fastapi.responses import Response

from app.presentation.dependencies import ServicesDependency
from app.presentation.errors import ApiError
from app.presentation.questions import load_questions
from app.presentation.schemas.ask import CorpusId

router = APIRouter(prefix="/api/evaluations", tags=["evaluation"])
MAX_UPLOAD = 2 * 1024 * 1024


@router.post("", status_code=202)
def start(
    service: ServicesDependency,
    request: Request,
    tasks: BackgroundTasks,
    file: Annotated[UploadFile, File()],
    corpus_id: CorpusId = "default",
    as_of: date | None = None,
) -> dict:
    """Accept a run and return its initial progress."""
    extension = PurePosixPath(file.filename or "").suffix.lower()
    if extension not in {".jsonl", ".xlsx"}:
        raise ApiError(400, "INVALID_EVALUATION_FILE", "Загрузите файл JSONL или XLSX.")
    raw = file.file.read(MAX_UPLOAD + 1)
    if not raw or len(raw) > MAX_UPLOAD:
        raise ApiError(
            400, "INVALID_EVALUATION_FILE", "Файл должен быть ненулевым и не больше 2 МиБ."
        )
    evaluations = service.evaluations
    job = evaluations.start(load_questions(raw, extension), corpus_id, as_of)
    tasks.add_task(evaluations.run, job["id"])
    return job


@router.get("/{run_id}")
def status(service: ServicesDependency, run_id: str, request: Request) -> dict:
    """Read the most recent externally visible state."""
    return service.evaluations.status(run_id)


@router.post("/{run_id}/repeat", status_code=202)
def repeat(
    service: ServicesDependency, run_id: str, request: Request, tasks: BackgroundTasks
) -> dict:
    """Reuse the original questions, corpus and effective date."""
    evaluations = service.evaluations
    job = evaluations.repeat(run_id)
    tasks.add_task(evaluations.run, job["id"])
    return job


@router.get("/{run_id}/results")
def download(service: ServicesDependency, run_id: str, request: Request) -> Response:
    """Serialize completed rows as UTF-8 JSON Lines."""
    rows = service.evaluations.results(run_id)
    content = "".join(json.dumps(asdict(row), ensure_ascii=False) + "\n" for row in rows)
    time = datetime.now().strftime("%Y%m%d-%H%M%S")
    filename = quote(f"results_Арсенал-RAG_{time}_{run_id[:6]}.jsonl", safe="")
    return Response(
        content,
        media_type="application/x-ndjson",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{filename}"},
    )
