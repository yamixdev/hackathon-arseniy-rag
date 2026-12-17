"""Typed use-case inputs and outputs."""

from dataclasses import dataclass, field
from datetime import date
from typing import Literal

from app.domain.access import SearchScope

type Confidence = Literal["low", "medium", "high"]


@dataclass(frozen=True)
class History:
    """One user or assistant message."""

    role: str
    content: str


@dataclass(frozen=True)
class AskCommand:
    """Original question plus the trusted server scope."""

    question: str
    company: str | None = None
    top_k: int | None = None
    history: list[History] = field(default_factory=list)
    scope: SearchScope = field(default_factory=SearchScope)
    as_of: date | None = None


@dataclass(frozen=True)
class Generation:
    """Generated text with proposed evidence numbers."""

    answer: str
    used: list[int]
    confidence: Confidence
    missing: bool


@dataclass(frozen=True)
class Source:
    """A numbered, displayable citation."""

    id: int
    chunk_id: int
    doc_id: str
    doc_title: str
    company: str
    doc_type: str
    page: int | None
    section: str | None
    snippet: str
    score: float
    revision: str = ""
    locator: str | None = None
    owner: str | None = None


@dataclass(frozen=True)
class Option:
    """Company choice for clarification."""

    id: str
    label: str


@dataclass(frozen=True)
class Answer:
    """An answer, a clarification or an explicit refusal."""

    status: Literal["ok", "no_answer", "clarification", "error"]
    answer_md: str
    confidence: Confidence = "low"
    missing_info: bool = True
    sources: list[Source] = field(default_factory=list)
    question: str | None = None
    options: list[Option] | None = None
    generation_error: str | None = None
