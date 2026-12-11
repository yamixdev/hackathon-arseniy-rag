from typing import Literal

from pydantic import BaseModel, Field

from app.schemas.ask import CompanyId

DocumentType = Literal["manual", "regulation", "contract", "act", "protocol", "other"]


class IndexedChunk(BaseModel):
    text: str = Field(min_length=1, max_length=25_000)
    section: str | None = Field(default=None, max_length=500)
    page: int | None = Field(default=None, ge=1)


class IndexedDocument(BaseModel):
    id: str = Field(min_length=1, max_length=200)
    title: str = Field(min_length=1, max_length=500)
    source_path: str
    doc_type: DocumentType = "other"
    visibility: list[CompanyId | Literal["shared"]] = Field(min_length=1)
    pages: int | None = Field(default=None, ge=1)
    ocr_used: bool = False
    doc_date: str | None = None
    counterparty: str | None = None
    chunks: list[IndexedChunk] = Field(min_length=1)
