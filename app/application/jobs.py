"""Durable job submission, execution and recovery policy."""

from collections.abc import Callable
from dataclasses import dataclass
from time import monotonic
from typing import Protocol
from uuid import uuid4

from app.application.documents import validate_upload
from app.application.errors import ApplicationError
from app.domain.access import visibility as normalize_visibility
from app.domain.documents import corpus


class ReindexBusy(ApplicationError):
    code = "REINDEX_IN_PROGRESS"


class MissingJob(ApplicationError):
    code = "NOT_FOUND"


@dataclass(frozen=True)
class Job:
    id: str
    kind: str
    payload: dict
    attempts: int


class JobStore(Protocol):
    def schedule(self, task_id: str) -> None: ...
    def pending(self) -> list[str]: ...
    def claim(self, task_id: str) -> Job | None: ...
    def finish(self, job: Job, error: str | None) -> None: ...
    def status(self, task_id: str) -> str: ...


@dataclass(frozen=True)
class Upload:
    """Immutable upload metadata bound to a verified original."""

    id: str
    filename: str
    visibility: tuple[str, ...]
    corpus_id: str
    digest: str
    owner: str | None


class UploadStore(Protocol):
    def queue_upload(self, upload: Upload) -> None: ...


class Jobs:
    """Persist inputs before acknowledgment. A lost worker may replay work."""

    def __init__(
        self,
        store: JobStore,
        documents: UploadStore,
        save: Callable[[bytes], str],
        handlers: dict[str, Callable[[Job], None]],
        event: Callable[..., None],
    ):
        self.store = store
        self.documents = documents
        self.save = save
        self.handlers = handlers
        self.event = event

    def upload(
        self,
        filename: str,
        raw: bytes,
        visibility: list[str],
        corpus_id: str,
        owner: str | None = None,
    ) -> str:
        validate_upload(filename, raw)
        corpus(corpus_id)
        visibility = normalize_visibility(visibility)
        digest = self.save(raw)
        doc_id = uuid4().hex
        self.documents.queue_upload(
            Upload(doc_id, filename, tuple(visibility), corpus_id, digest, owner)
        )
        return doc_id

    def reindex(self) -> dict:
        task_id = uuid4().hex
        self.store.schedule(task_id)
        return {"task_id": task_id, "status": "started"}

    def get(self, task_id: str) -> dict:
        return {"task_id": task_id, "status": self.store.status(task_id)}

    def recover(self, pending: list[str]) -> None:
        for task_id in pending:
            self.run(task_id)

    def run(self, task_id: str) -> None:

        job = self.store.claim(task_id)
        if not job:
            return
        start = monotonic()
        error = None
        try:
            if job.attempts > 3:
                raise RuntimeError("Interrupted too many times")
            self.handlers[job.kind](job)
        except Exception as exc:  # noqa: BLE001 - mark even unexpected failures terminal
            error = type(exc).__name__
        self.store.finish(job, error)
        self.event(
            "job_finished",
            job_id=job.id,
            stage=job.kind,
            attempt=job.attempts,
            error=error,
            duration_ms=round((monotonic() - start) * 1000),
        )
