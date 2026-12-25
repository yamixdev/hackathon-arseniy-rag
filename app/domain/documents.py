"""Corpus identity and inclusive-start, exclusive-end validity."""

import re
from dataclasses import dataclass
from datetime import date
from typing import Literal

from app.domain.errors import DomainError

CORPUS_PATTERN = r"^[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}$"


def corpus(value: str) -> str:
    """Validate a stable namespace before using it as a storage key."""
    if not re.fullmatch(CORPUS_PATTERN, value):
        raise DomainError("Invalid corpus id")
    return value


@dataclass(frozen=True)
class Period:
    """Date of publication is independent of ingestion time."""

    start: date
    end: date | None = None

    def __post_init__(self) -> None:
        """Enforce a nonempty inclusive-start, exclusive-end validity period."""
        if self.end is not None and self.end <= self.start:
            raise DomainError("Invalid effective period")


DocumentType = Literal["manual", "regulation", "contract", "act", "protocol", "other"]
