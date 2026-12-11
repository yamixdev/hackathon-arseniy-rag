import json
import logging
from dataclasses import asdict, dataclass, field
from io import BytesIO
from threading import Lock
from time import perf_counter
from typing import Literal
from uuid import uuid4
from xml.etree.ElementTree import ParseError
from zipfile import BadZipFile, ZipFile

from openpyxl import load_workbook
from openpyxl.utils.exceptions import InvalidFileException
from pydantic import BaseModel, Field, StrictInt, StrictStr, ValidationError, field_validator

from app.ai.llm import LLMError
from app.api.errors import ApiError
from app.schemas.ask import AskRequest
from app.services.answer_service import AnswerService

logger = logging.getLogger(__name__)
MAX_QUESTIONS = 100
MAX_XLSX_CONTENT = 16 * 1024 * 1024
RECENT_RUNS = 8


class EvaluationQuestion(BaseModel):
    # The grading fields from the user file are deliberately never stored.
    id: StrictInt | StrictStr
    question: str = Field(strict=True, min_length=1, max_length=2000)

    @field_validator("question")
    @classmethod
    def require_text(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Empty question")
        return value

    @field_validator("id")
    @classmethod
    def require_id(cls, value: int | str) -> int | str:
        if isinstance(value, str) and (not value.strip() or len(value) > 100):
            raise ValueError("Invalid id")
        return value


def _xlsx_rows(raw: bytes):
    with ZipFile(BytesIO(raw)) as archive:
        if sum(item.file_size for item in archive.infolist()) > MAX_XLSX_CONTENT:
            raise ValueError("XLSX content limit exceeded")
    workbook = load_workbook(BytesIO(raw), read_only=True, data_only=True, keep_links=False)
    try:
        # The organizer's question file contains one table on the first sheet.
        rows = workbook.worksheets[0].iter_rows(max_col=64, values_only=True)
        headers = [str(cell).strip().lstrip("\ufeff").casefold() for cell in next(rows, ())]
        question = next(
            (i for i, name in enumerate(headers) if name in {"вопрос", "question"}), None
        )
        identifier = next((i for i, name in enumerate(headers) if name in {"№", "id"}), None)
        if question is None or identifier is None:
            raise ValueError("Missing id or question column")
        for number, row in enumerate(rows, 2):
            if any(cell is not None for cell in row):
                yield number, {"id": row[identifier], "question": row[question]}
    finally:
        workbook.close()


def load_questions(raw: bytes, extension: str) -> tuple[EvaluationQuestion, ...]:
    questions = []
    ids = set()
    row_number = 1
    try:
        if extension == ".xlsx":
            rows = _xlsx_rows(raw)
        else:
            rows = (
                (number, json.loads(line))
                for number, line in enumerate(raw.decode("utf-8-sig").splitlines(), 1)
                if line.strip()
            )
        for row_number, row in rows:
            question = EvaluationQuestion.model_validate(row)
            if str(question.id) in ids or len(questions) >= MAX_QUESTIONS:
                raise ValueError("Duplicate ids or too many questions")
            questions.append(question)
            ids.add(str(question.id))
    except (
        ValueError,
        KeyError,
        IndexError,
        BadZipFile,
        InvalidFileException,
        OSError,
        ParseError,
    ) as error:
        if isinstance(error, json.JSONDecodeError):
            message = "В JSONL есть строка с повреждённым JSON."
        else:
            message = f"Проверьте строку {row_number}, уникальность ID и формат файла."
        raise ApiError(400, "INVALID_EVALUATION_FILE", message) from error
    if not questions:
        raise ApiError(400, "INVALID_EVALUATION_FILE", "Файл не содержит вопросов.")
    return tuple(questions)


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
    def __init__(self, answer_service: AnswerService) -> None:
        self.answers = answer_service
        self._lock = Lock()
        self._runs: dict[str, EvaluationRun] = {}
        self._active: str | None = None

    def _find(self, run_id: str) -> EvaluationRun:
        run = self._runs.get(run_id)
        if run is None:
            raise ApiError(404, "NOT_FOUND", "Прогон не найден.")
        return run

    def start(self, questions: tuple[EvaluationQuestion, ...]) -> dict:
        with self._lock:
            if self._active is not None:
                raise ApiError(409, "EVALUATION_IN_PROGRESS", "Другой прогон уже выполняется.")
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
                raise ApiError(409, "EVALUATION_IN_PROGRESS", "Дождитесь окончания прогона.")
            rows = tuple(run.rows)
        return "".join(json.dumps(asdict(row), ensure_ascii=False) + "\n" for row in rows)

    def run(self, run_id: str) -> None:
        with self._lock:
            run = self._find(run_id)
        try:
            for question in run.questions:
                row = self._answer(question)
                with self._lock:
                    run.rows.append(row)
                    run.errors += bool(row.error)
        finally:
            with self._lock:
                run.state = "completed" if len(run.rows) == len(run.questions) else "failed"
                self._active = None

    def _answer(self, question: EvaluationQuestion) -> EvaluationRow:
        started = perf_counter()
        text, sources, error_code = "", [], ""
        try:
            answer = self.answers.answer(AskRequest(question=question.question), evaluation=True)
            text = answer.answer_md
            sources = list(dict.fromkeys(source.doc_title for source in answer.sources))
            error_code = answer.generation_error or (
                "ANSWER_ERROR" if answer.status == "error" else ""
            )
        except (ApiError, LLMError) as error:
            error_code = error.code
        except ValidationError:
            error_code = "BAD_REQUEST"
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
