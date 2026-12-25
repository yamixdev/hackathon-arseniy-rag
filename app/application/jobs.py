"""Durable job submission, execution and recovery policy."""

from collections.abc import Callable
from dataclasses import dataclass
from threading import Lock
from time import monotonic, sleep
from typing import Protocol
from uuid import uuid4

from app.application.documents import DEFAULT_UPLOAD_POLICY, UploadPolicy
from app.application.errors import ApplicationError
from app.domain.access import visibility as normalize_visibility
from app.domain.documents import corpus


class ReindexBusy(ApplicationError):
    """A full index rebuild is already scheduled."""

    code = "REINDEX_IN_PROGRESS"


class MissingJob(ApplicationError):
    """No retained rebuild has the supplied identifier."""

    code = "NOT_FOUND"


@dataclass(frozen=True)
class Job:
    """One claimed operation and its attempt number."""

    id: str
    kind: str
    payload: dict
    attempts: int


class JobStore(Protocol):
    """Atomically enqueue, claim and finalize local tasks."""

    def schedule(self, task_id: str) -> None:
        """Persist an exclusive rebuild request before acknowledging it."""
        ...

    def pending(self) -> list[str]:
        """Recover unfinished operations from their durable input references."""
        ...

    def claim(self, task_id: str) -> Job | None:
        """Acquire one pending operation and increment its attempt count."""
        ...

    def finish(self, job: Job, error: str | None) -> None:
        """Commit the outcome after reconciling already published data."""
        ...

    def status(self, task_id: str) -> str:
        """Read the externally visible state of the operation."""
        ...

    def cancel(self, task_id: str) -> bool:
        """Persist cancellation without reclaiming a running handler."""
        ...

    def expired(self, seconds: int, active: set[str]) -> list[str]:
        """Return abandoned claims while excluding operations owned by this process."""
        ...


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
    """Create an upload and its durable job in the same transaction."""

    def queue_upload(self, upload: Upload) -> None:
        """Persist the document placeholder and input reference in one transaction."""
        ...


class Jobs:
    """Persist inputs before acknowledgment. A lost worker may replay work."""

    def __init__(
        self,
        store: JobStore,
        documents: UploadStore,
        save: Callable[[bytes], str],
        handlers: dict[str, Callable[[Job], None]],
        event: Callable[..., None],
        policy: UploadPolicy = DEFAULT_UPLOAD_POLICY,
    ) -> None:
        """Bind durable job inputs, handlers and process-local ownership tracking."""
        self.policy = policy
        self.store = store
        self.documents = documents
        self.save = save
        self.handlers = handlers
        self.event = event
        self._lock = Lock()
        self._active: set[str] = set()
        self._unfinished: dict[str, tuple[Job, str | None]] = {}

    def upload(
        self,
        filename: str,
        raw: bytes,
        visibility: list[str],
        corpus_id: str,
        owner: str | None = None,
    ) -> str:
        """Store the original before returning the new document ID."""
        self.policy.validate(filename, raw)
        corpus(corpus_id)
        visibility = normalize_visibility(visibility)
        digest = self.save(raw)
        doc_id = uuid4().hex
        self.documents.queue_upload(
            Upload(doc_id, filename, tuple(visibility), corpus_id, digest, owner)
        )
        return doc_id

    def reindex(self) -> dict:
        """Schedule an exclusive rebuild of the full-text index."""
        self._flush()
        task_id = uuid4().hex
        self.store.schedule(task_id)
        return {"task_id": task_id, "status": "started"}

    def get(self, task_id: str) -> dict:
        """Load a retained record by its public identifier."""
        self._flush()
        return {"task_id": task_id, "status": self.store.status(task_id)}

    def cancel(self, task_id: str) -> bool:
        """Prevent pending work and preserve a cancellation against late completion."""
        return self.store.cancel(task_id)

    def _flush(self) -> None:
        """Retry only the outstanding acknowledgements, never their handlers."""
        with self._lock:
            for task_id in tuple(self._unfinished):
                self.store.finish(*self._unfinished[task_id])
                del self._unfinished[task_id]

    def _finish(self, job: Job, error: str | None) -> None:
        """Keep the original outcome available after exhausting bounded retries."""
        for attempt in range(3):
            try:
                self.store.finish(job, error)
                return
            except Exception:
                if attempt == 2:
                    with self._lock:
                        self._unfinished[job.id] = (job, error)
                    raise
                sleep(0.05 * (attempt + 1))

    def reconcile(self, expiry_seconds: int = 120) -> None:
        """Retry acknowledgements and recover abandoned claims without stealing active work."""
        self._flush()
        with self._lock:
            active = self._active.copy()
        for task_id in self.store.expired(expiry_seconds, active):
            self.run(task_id)

    def recover(self, pending: list[str]) -> None:
        """Resume interrupted work from its durable checkpoint."""
        for task_id in pending:
            self.run(task_id)

    def run(self, task_id: str) -> None:
        """Execute pending work and persist its outcome."""
        with self._lock:
            if task_id in self._active:
                return
            self._active.add(task_id)
        try:
            self._run(task_id)
        finally:
            with self._lock:
                self._active.discard(task_id)

    def _run(self, task_id: str) -> None:
        """Claim one durable job and reconcile its outcome after bounded execution."""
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
        self._finish(job, error)
        self.event(
            "job_finished",
            job_id=job.id,
            stage=job.kind,
            attempt=job.attempts,
            error=error,
            duration_ms=round((monotonic() - start) * 1000),
        )
