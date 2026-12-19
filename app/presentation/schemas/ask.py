"""Public chat request and response contracts."""

from typing import Annotated, Literal

from pydantic import BaseModel, Field

from app.domain.access import CompanyId

TopK = Annotated[int, Field(ge=1, le=8, strict=True)]
Confidence = Literal["high", "medium", "low"]


class HistoryMessage(BaseModel):
    """One bounded chat turn."""

    role: Literal["user", "assistant"]
    content: str = Field(max_length=2000)


from datetime import date

from app.domain.documents import CORPUS_PATTERN

CorpusId = Annotated[str, Field(pattern=CORPUS_PATTERN)]


class AskRequest(BaseModel):
    """Question, optional search filters and recent conversation."""

    corpus_id: CorpusId = "default"
    as_of: date | None = None
    question: str = Field(min_length=1, max_length=2000)
    company: CompanyId | None = None
    top_k: TopK | None = None
    history: list[HistoryMessage] = Field(default_factory=list, max_length=6)


class Source(BaseModel):
    """A numbered source with display metadata and stable coordinates."""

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


class Option(BaseModel):
    """One company available for clarification."""

    id: str
    label: str


class Answer(BaseModel):
    """Response body before request metadata is attached."""

    status: Literal["ok", "no_answer", "clarification", "error"]
    answer_md: str
    confidence: Confidence = "low"
    missing_info: bool = True
    sources: list[Source] = Field(default_factory=list)
    question: str | None = None
    options: list[Option] | None = None
    generation_error: str | None = None


class AskResponse(Answer):
    """Chat result with request identity and latency."""

    request_id: str
    latency_ms: int
