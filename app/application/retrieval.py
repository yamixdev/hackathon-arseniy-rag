"""Select eligible passages before building any provider messages."""

import re
from collections import Counter
from collections.abc import Callable
from dataclasses import replace
from math import log

from app.application.validation import excerpt
from app.domain.evidence import VERSION, EvidenceSet, Fragment, focus, matches_version


class PreserveOrder:
    """Baseline ranker retaining FTS order."""

    def rank(self, question: str, hits: list[Fragment]) -> list[Fragment]:
        """Pass the already ordered results through."""
        return hits


class LexicalReranker:
    """Promote rare query terms across authorized candidates without length penalties."""

    def __init__(self, tokenize: Callable[[str], list[str]]) -> None:
        self.tokenize = tokenize

    def rank(self, question: str, hits: list[Fragment]) -> list[Fragment]:
        """Use local inverse frequency so shared headers do not hide specific table rows."""
        query = set(self.tokenize(question))
        matches = [query.intersection(self.tokenize(hit.text)) for hit in hits]
        counts = Counter(term for match in matches for term in match)
        weights = {term: 1 + log((len(hits) + 1) / (count + 1)) for term, count in counts.items()}
        scores = [sum(weights[term] for term in match) for match in matches]
        return [hit for _, hit in sorted(zip(scores, hits), key=lambda row: -row[0])]


def eligible_passages(
    question: str,
    hits: list[Fragment],
    mentioned: set[str],
    years: set[str],
    threshold: float,
    *,
    historical: bool = False,
) -> list[Fragment]:
    """Filter all candidates before deciding whether clarification is needed."""
    result: list[Fragment] = []
    seen: set[tuple[str, str]] = set()
    for hit in hits:
        if len(mentioned) > 1 and not set(hit.visibility).intersection(mentioned | {"shared"}):
            continue
        text = f"{hit.doc_title} {hit.section or ''} {hit.text}"
        if years and not historical and not years.intersection(re.findall(r"\b[0-9]{4}\b", text)):
            continue
        if hit.coverage < threshold or not matches_version(question, text):
            continue
        key = hit.doc_id, hit.text
        if key in seen:
            continue
        window = focus(hit.text, question)
        if not matches_version(question, version_context(hit, window)):
            continue
        seen.add(key)
        result.append(replace(hit, text=window))
    return result


def _prioritize_versions(passages: list[Fragment], requested: set[str]) -> list[Fragment]:
    """Reserve space for each version before accepting redundant passages."""
    if len(requested) < 2:
        return passages
    pending = requested.copy()
    primary = []
    extras = []
    for hit in passages:
        versions = pending.intersection(VERSION.findall(version_context(hit, hit.text)))
        if versions:
            pending.difference_update(versions)
            primary.append(hit)
        else:
            extras.append(hit)
    return primary + extras


def build_evidence(question: str, passages: list[Fragment], limit: int) -> EvidenceSet:
    """Apply display limits to already eligible passages."""
    sections: dict[tuple[str, str | None], int] = {}
    result: list[Fragment] = []
    requested = set(VERSION.findall(question))
    for hit in _prioritize_versions(passages, requested):
        section = (hit.doc_id, hit.section)
        if sections.get(section, 0) >= 2:
            continue
        sections[section] = sections.get(section, 0) + 1
        result.append(hit)
        if len(result) >= limit:
            break
    for passage in result:
        requested.difference_update(VERSION.findall(version_context(passage, passage.text)))
    return EvidenceSet(()) if requested else EvidenceSet(tuple(result))


def version_context(fragment: Fragment, text: str) -> str:
    """Match the same metadata and bounded text displayed with a source."""
    return f"{fragment.doc_title} {fragment.section or ''} {excerpt(text, 300)}"
