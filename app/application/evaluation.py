import json
import logging
from dataclasses import asdict, dataclass, field
from threading import Lock
from time import perf_counter
from typing import Literal
from uuid import uuid4

from app.application.answering import AnswerQuestion
from app.application.errors import ApplicationError
from app.application.models import AskCommand

logger = logging.getLogger(__name__)
RECENT_RUNS = 8


class RunNotFound(ApplicationError):
    code = "NOT_FOUND"


class RunBusy(ApplicationError):
    code = "EVALUATION_IN_PROGRESS"


@dataclass(frozen=True)
class EvaluationQuestion:
    id: int | str
    question: str


@dataclass(frozen=True)
class EvaluationRow:
    id: int | str
    question: str
    answer: str
    sources_found: list[str]
    latency_sec: float
    error: str


@dataclass
class EvaluationRun:
    id: str
    questions: tuple[EvaluationQuestion, ...]
    rows: list[EvaluationRow] = field(default_factory=list)
    state: Literal["running", "completed", "failed"] = "running"
    errors: int = 0

    def summary(self) -> dict:
        return {
            "id": self.id,
            "status": self.state,
            "total": len(self.questions),
            "processed": len(self.rows),
            "errors": self.errors,
        }


class Evaluations:
    def __init__(self, answer_service: AnswerQuestion) -> None:
        self.answers = answer_service
        self._lock = Lock()
        self._runs: dict[str, EvaluationRun] = {}
        self._active: str | None = None

    def _find(self, run_id: str) -> EvaluationRun:
        run = self._runs.get(run_id)
        if run is None:
            raise RunNotFound("Прогон не найден.")
        return run

    def start(self, questions: tuple[EvaluationQuestion, ...]) -> dict:
        with self._lock:
            if self._active is not None:
                raise RunBusy("Другой прогон уже выполняется.")
            if len(self._runs) >= RECENT_RUNS:
                del self._runs[next(iter(self._runs))]
            run = EvaluationRun(uuid4().hex, questions)
            self._runs[run.id] = run
            self._active = run.id
            return run.summary()

    def repeat(self, run_id: str) -> dict:
        with self._lock:
            questions = self._find(run_id).questions
        return self.start(questions)

    def status(self, run_id: str) -> dict:
        with self._lock:
            return self._find(run_id).summary()

    def export(self, run_id: str) -> str:
        with self._lock:
            run = self._find(run_id)
            if run.state != "completed":
                raise RunBusy("Дождитесь окончания прогона.")
            rows = tuple(run.rows)
        return "".join(json.dumps(asdict(row), ensure_ascii=False) + "\n" for row in rows)

    async def run(self, run_id: str) -> None:
        with self._lock:
            run = self._find(run_id)
        try:
            for question in run.questions:
                row = await self._answer(question)
                with self._lock:
                    run.rows.append(row)
                    run.errors += bool(row.error)
        finally:
            with self._lock:
                run.state = "completed" if len(run.rows) == len(run.questions) else "failed"
                self._active = None

    async def _answer(self, question: EvaluationQuestion) -> EvaluationRow:
        started = perf_counter()
        text, sources, error_code = "", [], ""
        try:
            answer = await self.answers.answer(
                AskCommand(question=question.question), evaluation=True
            )
            text = answer.answer_md
            sources = list(dict.fromkeys(source.doc_title for source in answer.sources))
            error_code = answer.generation_error or (
                "ANSWER_ERROR" if answer.status == "error" else ""
            )
        except ApplicationError as error:
            error_code = error.code
        except Exception as error:  # noqa: BLE001 - individual failures must not abort the batch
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
