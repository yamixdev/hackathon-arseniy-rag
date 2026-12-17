"""Select eligible passages before building any provider messages."""

import re
from dataclasses import replace

from app.domain.evidence import EvidenceSet, Fragment, focus, matches_version


class PreserveOrder:
    """Baseline ranker retaining FTS order."""

    def rank(self, question: str, hits: list[Fragment]) -> list[Fragment]:
        """Pass the already ordered results through."""
        return hits


def build_evidence(
    question: str,
    hits: list[Fragment],
    mentioned: set[str],
    years: set[str],
    threshold: float,
    limit: int,
    *,
    historical: bool = False,
) -> EvidenceSet:
    """Choose one ordered, deduplicated and bounded sequence of passages."""
    result: list[Fragment] = []
    sections: dict[tuple[str, str | None], int] = {}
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
        section = (hit.doc_id, hit.section)
        if sections.get(section, 0) >= 2:
            continue
        sections[section] = sections.get(section, 0) + 1
        seen.add(key)
        result.append(replace(hit, text=focus(hit.text, question)))
        if len(result) >= limit:
            break
    return EvidenceSet(tuple(result))
