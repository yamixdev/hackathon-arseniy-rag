"""Exact dotted identifiers in source evidence."""

import re
from dataclasses import dataclass

VERSION = re.compile(r"(?:(?<![\d.])|(?<=[vV]\.))\d+(?:\.\d+)+(?!\d|\.\d)")


def matches_version(question: str, text: str) -> bool:
    """Reject passages citing none of the requested dotted versions."""
    requested = set(VERSION.findall(question))
    return not requested or bool(requested.intersection(VERSION.findall(text)))


def focus(text: str, question: str, limit: int = 3600) -> str:
    """Keep the strongest literal match near the beginning of a long passage."""
    requested = set(VERSION.findall(question))
    if requested:
        for match in VERSION.finditer(text):
            if match[0] in requested:
                start = max(0, match.start() - 110)
                return "…" + text[start : start + limit - 1] if start else text[:limit]
    if len(text) <= limit:
        return text
    terms = sorted(set(re.findall(r"[\w.-]+", question)), key=lambda t: (-len(t), t))
    for term in terms:
        if len(term) < 2:
            continue
        hit = re.search(re.escape(term), text, re.IGNORECASE)
        if hit:
            if hit.end() <= 260:
                return text[:limit]
            start = max(0, hit.start() - 110)
            return "…" + text[start : start + limit - 1]
    return text[:limit]


@dataclass(frozen=True)
class Fragment:
    """Candidate tied to a specific location and visibility set."""

    chunk_id: int
    doc_id: str
    doc_title: str
    company: str
    doc_type: str
    page: int | None
    section: str | None
    text: str
    score: float
    coverage: float
    visibility: tuple[str, ...] = ()
    owner: str | None = None
    revision: str = ""
    locator: str | None = None
    context: tuple["Fragment", ...] = ()


@dataclass(frozen=True, slots=True)
class EvidenceSet:
    """Final ordered passages passed to generation, validation and caching."""

    fragments: tuple[Fragment, ...]
