"""Read only identifiers and question text from untrusted input files."""

import json
import logging
from collections.abc import Iterator
from io import BytesIO
from xml.etree.ElementTree import ParseError
from zipfile import BadZipFile, ZipFile

from openpyxl import load_workbook
from openpyxl.utils.exceptions import InvalidFileException
from pydantic import BaseModel, Field, StrictInt, StrictStr, field_validator

from app.application.evaluation import EvaluationQuestion
from app.presentation.errors import ApiError

logger = logging.getLogger(__name__)
MAX_QUESTIONS = 100
MAX_XLSX_CONTENT = 16 * 1024 * 1024


class QuestionRow(BaseModel):
    # The grading fields from the user file are deliberately never stored.
    """Validate the two fields accepted by the evaluation service."""

    id: StrictInt | StrictStr
    question: str = Field(strict=True, min_length=1, max_length=2000)

    @field_validator("question")
    @classmethod
    def require_text(cls, value: str) -> str:
        """Reject whitespace-only questions without normalizing the original."""
        if not value.strip():
            raise ValueError("Empty question")
        return value

    @field_validator("id")
    @classmethod
    def require_id(cls, value: int | str) -> int | str:
        """Reject blank identifiers."""
        if isinstance(value, str) and (not value.strip() or len(value) > 100):
            raise ValueError("Invalid id")
        return value


def _xlsx_rows(raw: bytes) -> Iterator[tuple[int, dict]]:
    """Yield identifiers and questions from the first worksheet without grading fields."""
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
    """Read a bounded batch and reject duplicate identifiers."""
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
            question = EvaluationQuestion(**QuestionRow.model_validate(row).model_dump())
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
