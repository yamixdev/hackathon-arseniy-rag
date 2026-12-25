"""Validate the prepared JSON index at its import boundary."""

from datetime import date
from typing import Literal

from pydantic import BaseModel, Field, field_validator

from app.domain.access import CompanyId
from app.domain.access import visibility as validate_visibility
from app.domain.documents import DocumentType


class IndexedChunk(BaseModel):
    """Text and coordinates supplied by an ingestion adapter."""

    locator: str | None = None
    context_refs: list[str] = Field(default_factory=list)
    text: str = Field(min_length=1, max_length=25_000)
    section: str | None = Field(default=None, max_length=500)
    page: int | None = Field(default=None, ge=1)


class IndexedDocument(BaseModel):
    """One prepared document with explicit visibility."""

    id: str = Field(min_length=1, max_length=200)
    title: str = Field(min_length=1, max_length=500)
    source_path: str
    owner: CompanyId | None = None
    valid_from: date | None = None
    valid_to: date | None = None
    content_hash: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")
    doc_type: DocumentType = "other"
    visibility: list[CompanyId | Literal["shared"]] = Field(min_length=1)
    pages: int | None = Field(default=None, ge=1)
    ocr_used: bool = False
    doc_date: str | None = None
    counterparty: str | None = None
    chunks: list[IndexedChunk] = Field(min_length=1)

    @field_validator("visibility")
    @classmethod
    def check_visibility(cls, values: list[str]) -> list[str]:
        """Accept exactly one shared marker or a set of companies."""
        validate_visibility(values)
        return list(dict.fromkeys(values))
