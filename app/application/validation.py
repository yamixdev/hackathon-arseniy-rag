"""Validate references and project them onto the cited evidence."""

import re
from collections.abc import Sequence

from app.application.errors import LLMInvalidResponse
from app.application.models import Answer, Generation, Source
from app.domain.evidence import Fragment

# Keep every adjacent numeric citation, while excluding Markdown links and definitions.
CITATION = re.compile(r"(?<!\\)\[([0-9]+)\](?!(?:\[[0-9]+\])*(?:[:(]|\[(?![0-9]+\])))")
MARKDOWN = re.compile(r"([\\`*_{}\[\]<>])")


def source(number: int, fragment: Fragment) -> Source:
    """Project one numbered passage with its original coordinates."""
    return Source(
        id=number,
        chunk_id=fragment.chunk_id,
        doc_id=fragment.doc_id,
        doc_title=fragment.doc_title,
        company=fragment.company,
        doc_type=fragment.doc_type,
        page=fragment.page,
        section=fragment.section,
        snippet=excerpt(fragment.text, 300),
        score=fragment.score,
        revision=fragment.revision,
        locator=fragment.locator,
        owner=fragment.owner,
    )


def excerpt(text: str, limit: int) -> str:
    """Compact whitespace and truncate near a word boundary."""
    compact = " ".join(text.split())
    if len(compact) <= limit:
        return compact
    prefix = compact[: limit - 1]
    boundary = prefix.rfind(" ")
    return (prefix[:boundary] if boundary >= limit // 2 else prefix) + "…"


def no_answer() -> Answer:
    """Return a refusal without unsupported citations."""
    return Answer(
        status="no_answer",
        answer_md="В предоставленных документах нет информации для ответа. "
        "Попробуйте указать название документа, модель оборудования или номер договора.",
    )


def extract(fragments: Sequence[Fragment], message: str) -> Answer:
    """Quote up to three passages with escaped Markdown."""
    bullets = []
    sources = []
    for number, fragment in enumerate(fragments[:3], 1):
        quote = MARKDOWN.sub(r"\\\1", excerpt(fragment.text, 600))
        bullets.append(f"- «{quote}» [{number}]")
        sources.append(source(number, fragment))
    return Answer(
        status="ok",
        answer_md=message + "\n\n" + "\n".join(bullets),
        confidence="low",
        missing_info=False,
        sources=sources,
    )


def render(generation: Generation, fragments: Sequence[Fragment]) -> Answer:
    """Reject inconsistent references and renumber citations in reading order."""
    if generation.missing:
        return no_answer()
    text = generation.answer.strip()
    markers = CITATION.findall(text)
    allowed = {str(number) for number in range(1, len(fragments) + 1)}
    if not set(markers) <= allowed:
        raise LLMInvalidResponse
    ids = list(dict.fromkeys(int(marker) for marker in markers))
    if not ids or not re.search(r"[^\W\d_]", CITATION.sub("", text)):
        raise LLMInvalidResponse
    if set(ids) != set(generation.used):
        raise LLMInvalidResponse
    indices = {number: position for position, number in enumerate(ids, 1)}
    return Answer(
        status="ok",
        answer_md=CITATION.sub(lambda match: f"[{indices[int(match[1])]}]", text),
        confidence=generation.confidence,
        missing_info=False,
        sources=[source(indices[number], fragments[number - 1]) for number in ids],
    )
