from typing import Annotated, Literal

from pydantic import BaseModel, Field, StringConstraints

CompanyId = Annotated[str, StringConstraints(pattern=r"^[a-z0-9][a-z0-9-]{0,62}$")]
TopK = Annotated[int, Field(ge=1, le=8, strict=True)]
Confidence = Literal["high", "medium", "low"]


class HistoryMessage(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(max_length=2000)


class AskRequest(BaseModel):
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


class AskResponse(Answer):
    request_id: str
    latency_ms: int
