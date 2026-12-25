"""Run questions in order and resume from the last durable row."""

import asyncio
import logging
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import date
from threading import Lock
from time import perf_counter
from typing import Literal, Protocol
from uuid import uuid4

from app.application.errors import ApplicationError
from app.application.models import AskCommand
from app.application.ports import Answerer
from app.domain.access import SearchScope
from app.domain.jobs import JobState, timestamp

logger = logging.getLogger(__name__)
RECENT_RUNS = 8


class RunNotFound(ApplicationError):
    """The requested run is outside the retained history."""

    code = "NOT_FOUND"


class RunBusy(ApplicationError):
    """Another run is active or this run is unfinished."""

    code = "EVALUATION_IN_PROGRESS"


@dataclass(frozen=True)
class EvaluationQuestion:
    """Input without grading fields."""

    id: int | str
    question: str


@dataclass(frozen=True)
class EvaluationRow:
    """One result in the original order, including per-question errors."""

    id: int | str
    question: str
    answer: str
    sources_found: list[str]
    latency_sec: float
    error: str


@dataclass
class EvaluationRun:
    """Checkpoint containing the original inputs and completed prefix."""

    id: str
    questions: tuple[EvaluationQuestion, ...]
    corpus_id: str = "default"
    as_of: date | None = None
    rows: list[EvaluationRow] = field(default_factory=list)
    state: Literal["running", "completed", "failed", "cancelled"] = "running"
    errors: int = 0
    attempts: int = 0
    created_at: str = field(default_factory=timestamp)
    finished_at: str | None = None

    @property
    def job_state(self) -> JobState:
        """Map the legacy run state to the common lifecycle contract."""
        return {
            "completed": JobState.SUCCEEDED,
            "failed": JobState.FAILED,
            "cancelled": JobState.CANCELLED,
        }.get(self.state, JobState.RUNNING)

    def summary(self) -> dict:
        """Return progress counters without exposing input text."""
        return {
            "id": self.id,
            "status": "failed" if self.state == "cancelled" else self.state,
            "total": len(self.questions),
            "processed": len(self.rows),
            "errors": self.errors,
        }


class RunStore(Protocol):
    """Persist and reload a bounded evaluation history."""

    def load(self) -> list[EvaluationRun]:
        """Read retained durable evaluation checkpoints in creation order."""
        ...

    def save(self, run: EvaluationRun) -> None:
        """Persist a complete checkpoint atomically before exposing it."""
        ...


class Evaluations:
    """Serialize evaluation runs while isolating individual failures."""

    def __init__(
        self, answer_service: Answerer, store: RunStore, event: Callable[..., None] | None = None
    ) -> None:
        """Restore retained runs and reserve the slot of any unfinished evaluation."""
        self.event = event
        self.answers = answer_service
        self._lock = Lock()
        self.store = store
        self._runs = {run.id: run for run in store.load()}
        self._active = next((r.id for r in self._runs.values() if r.state == "running"), None)

    async def recover(self) -> None:
        """Resume interrupted work from its durable checkpoint."""
        with self._lock:
            pending = [r.id for r in self._runs.values() if r.state == "running"]
        for run_id in pending:
            await self.run(run_id)

    def _find(self, run_id: str) -> EvaluationRun:
        """Read a retained run or raise the stable missing-run application error."""
        run = self._runs.get(run_id)
        if run is None:
            raise RunNotFound("Прогон не найден.")
        return run

    def start(
        self,
        questions: tuple[EvaluationQuestion, ...],
        corpus_id: str = "default",
        as_of: date | None = None,
    ) -> dict:
        """Accept a run and return its initial progress."""
        with self._lock:
            if self._active is not None:
                raise RunBusy("Другой прогон уже выполняется.")
            run = EvaluationRun(uuid4().hex, questions, corpus_id, as_of)
            self.store.save(run)
            if len(self._runs) >= RECENT_RUNS:
                del self._runs[next(iter(self._runs))]
            self._runs[run.id] = run
            self._active = run.id
            return run.summary()

    def repeat(self, run_id: str) -> dict:
        """Reuse the original questions, corpus and effective date."""
        with self._lock:
            previous = self._find(run_id)
        return self.start(previous.questions, previous.corpus_id, previous.as_of)

    def status(self, run_id: str) -> dict:
        """Read the most recent externally visible state."""
        with self._lock:
            return self._find(run_id).summary()

    def cancel(self, run_id: str) -> bool:
        """Persist cancellation before releasing the slot or discarding a late answer."""
        with self._lock:
            run = self._find(run_id)
            if run.state != "running":
                return False
            snapshot = replace(run, state="cancelled", finished_at=timestamp())
        return self._checkpoint(snapshot)

    def results(self, run_id: str) -> tuple[EvaluationRow, ...]:
        """Return ordered rows only after the entire run completes."""
        with self._lock:
            run = self._find(run_id)
            if run.state != "completed":
                raise RunBusy("Дождитесь окончания прогона.")
            rows = tuple(run.rows)
        return rows

    async def run(self, run_id: str) -> None:
        """Publish immutable checkpoints only after successful storage writes."""
        with self._lock:
            run = self._find(run_id)
            if run.state != "running":
                return
        run = replace(run, attempts=run.attempts + 1)
        await asyncio.to_thread(self._checkpoint, run)
        for question in run.questions[len(run.rows) :]:
            row = await self._answer(question, run)
            snapshot = replace(run, rows=[*run.rows, row], errors=run.errors + bool(row.error))
            try:
                if not await asyncio.to_thread(self._checkpoint, snapshot):
                    return
            except Exception:  # noqa: BLE001 - attempt a durable failure after a storage fault
                await asyncio.to_thread(
                    self._checkpoint, replace(run, state="failed", finished_at=timestamp())
                )
                return
            run = snapshot
        await asyncio.to_thread(
            self._checkpoint, replace(run, state="completed", finished_at=timestamp())
        )

    def _checkpoint(self, snapshot: EvaluationRun) -> bool:
        """Keep the live slot reserved if a write fails."""
        with self._lock:
            if self._find(snapshot.id).state == "cancelled":
                return False
            self.store.save(snapshot)
            self._runs[snapshot.id] = snapshot
            if snapshot.state != "running":
                self._active = next(
                    (r.id for r in self._runs.values() if r.state == "running"), None
                )

        if self.event:
            self.event(
                "evaluation_checkpoint",
                job_id=snapshot.id,
                state=snapshot.job_state.value,
                processed=len(snapshot.rows),
                errors=snapshot.errors,
                attempts=snapshot.attempts,
            )
        return True

    async def _answer(self, question: EvaluationQuestion, run: EvaluationRun) -> EvaluationRow:
        """Convert one answer or failure into an ordered evaluation result row."""
        started = perf_counter()
        text, sources, error_code = "", [], ""
        try:
            answer = await self.answers.answer(
                AskCommand(
                    question=question.question, scope=SearchScope(run.corpus_id), as_of=run.as_of
                ),
                evaluation=True,
            )
            text = answer.answer_md
            sources = list(dict.fromkeys(source.doc_title for source in answer.sources))
            error_code = answer.generation_error or (
                "ANSWER_ERROR" if answer.status == "error" else ""
            )
        except ApplicationError as error:
            error_code = error.code
        except Exception as error:  # noqa: BLE001 - individual failures must not abort the batch
            if self.event:
                self.event("evaluation_question_failed", job_id=run.id, error=type(error).__name__)
            else:
                logger.warning("Evaluation question failed (%s)", type(error).__name__)
            error_code = "INTERNAL"
        return EvaluationRow(
            question.id,
            question.question,
            text,
            sources,
            round(perf_counter() - started, 3),
            error_code,
        )
