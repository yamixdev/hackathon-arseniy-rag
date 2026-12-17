from typing import Annotated, Literal

from pydantic import BaseModel, Field

from app.domain.access import CompanyId

TopK = Annotated[int, Field(ge=1, le=8, strict=True)]
Confidence = Literal["high", "medium", "low"]


class HistoryMessage(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(max_length=2000)


from datetime import date

from app.domain.documents import CORPUS_PATTERN

CorpusId = Annotated[str, Field(pattern=CORPUS_PATTERN)]


class AskRequest(BaseModel):
    corpus_id: CorpusId = "default"
    as_of: date | None = None
    question: str = Field(min_length=1, max_length=2000)
    company: CompanyId | None = None
    top_k: TopK | None = None
    history: list[HistoryMessage] = Field(default_factory=list, max_length=6)


class Source(BaseModel):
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
    id: str
    label: str


class Answer(BaseModel):
    status: Literal["ok", "no_answer", "clarification", "error"]
    answer_md: str
    confidence: Confidence = "low"
    missing_info: bool = True
    sources: list[Source] = Field(default_factory=list)
    question: str | None = None
    options: list[Option] | None = None
    generation_error: str | None = None


class AskResponse(Answer):
    request_id: str
    latency_ms: int
