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
        """Bind the tokenizer shared with candidate search and coverage checks."""
        self.tokenize = tokenize

    def rank(self, question: str, hits: list[Fragment]) -> list[Fragment]:
        """Use local inverse frequency so shared headers do not hide specific table rows."""
        query = set(self.tokenize(question))
        matches = [query.intersection(self.tokenize(hit.text)) for hit in hits]
        counts = Counter(term for match in matches for term in match)
        weights = {term: 1 + log((len(hits) + 1) / (count + 1)) for term, count in counts.items()}
        scores = [sum(weights[term] for term in sorted(match)) for match in matches]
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


def _evidence_group(question: str, hit: Fragment) -> list[Fragment]:
    """Keep the eligible primary and bounded context from its exact authorized revision."""
    contexts = (replace(item, text=focus(item.text, question), context=()) for item in hit.context)
    return [
        replace(hit, context=()),
        *[
            context
            for context in contexts
            if context.doc_id == hit.doc_id
            and context.revision == hit.revision
            and context.visibility == hit.visibility
            and matches_version(question, version_context(context, context.text))
        ],
    ]


def _phrase_strength(query: list[str], body: list[str]) -> int:
    """Measure the longest exact query phrase without treating isolated words as phrases."""
    for length in range(min(5, len(query)), 2, -1):
        phrases = {tuple(query[i : i + length]) for i in range(len(query) - length + 1)}
        if any(tuple(body[i : i + length]) in phrases for i in range(len(body) - length + 1)):
            return length
    return 0


def _named_section_order(question: str, passages: list[Fragment]) -> list[Fragment]:
    """Prefer one explicitly named versioned section without narrowing comparisons."""
    titles = set()
    for hit in passages:
        for item in (hit, *hit.context):
            match = re.match(r"^([A-Za-z][A-Za-z0-9 -]*?)\s+[vV]\.?\s*\d+(?:\.\d+)+", item.text)
            if match:
                titles.add(match[1].strip())
    named = [
        title
        for title in titles
        if re.search(r"(?<!\w)" + re.escape(title) + r"(?!\w)", question, re.IGNORECASE)
    ]
    if len(named) != 1:
        return passages
    title = named[0].casefold()
    return sorted(passages, key=lambda hit: title not in (hit.section or "").casefold())


def _complementary_order(
    question: str,
    passages: list[Fragment],
    tokenize: Callable[[str], list[str]],
) -> list[Fragment]:
    """Cover complementary terms and local phrases before filling space with repeated facts."""

    def names(text: str) -> list[str]:
        """Split joined Latin names for matching without rewriting source text or identifiers."""
        return tokenize(re.sub(r"(?<=[a-z])(?=[A-Z])", " ", text))

    query = set(names(question))

    def related(text: str) -> set[str]:
        """Collect query words and nearby pairs so table subjects retain their attributes."""
        features: set[str] = set()
        for line in text.splitlines():
            tokens = names(line)
            matched = query.intersection(tokens)
            features.update(matched)
            features.update(
                "\x1f".join(sorted((left, right)))
                for position, left in enumerate(tokens)
                if left in query
                for right in tokens[position + 1 : position + 4]
                if right in query and left != right
            )
        return features

    features = [
        related(
            "\n".join(
                f"{item.section or ''} {item.text}" for item in _evidence_group(question, hit)
            )
        )
        for hit in passages
    ]
    absent = query - set().union(*features)
    features = [
        feature | absent.intersection(names(hit.doc_title))
        for feature, hit in zip(features, passages, strict=True)
    ]
    counts = Counter(term for feature in features for term in feature)
    weights = {term: 1 + log((len(passages) + 1) / (count + 1)) for term, count in counts.items()}
    remaining = list(range(len(passages)))
    covered: set[str] = set()
    ordered = []
    while remaining:
        best = max(remaining, key=lambda i: sum(weights[t] for t in sorted(features[i] - covered)))
        if not features[best] - covered:
            ordered.extend(passages[index] for index in remaining)
            break
        ordered.append(passages[best])
        covered.update(features[best])
        remaining.remove(best)
    strengths = {
        hit.chunk_id: _phrase_strength(names(question), names(hit.text)) for hit in passages
    }
    strongest = max(strengths.values(), default=0)
    ordered = sorted(
        ordered, key=lambda hit: -(strengths[hit.chunk_id] == strongest and strongest > 0)
    )
    return _named_section_order(question, ordered)


def build_evidence(
    question: str,
    passages: list[Fragment],
    limit: int,
    *,
    tokenize: Callable[[str], list[str]] | None = None,
) -> EvidenceSet:
    """Apply display limits to already eligible passages."""
    sections: dict[tuple[str, str | None], int] = {}
    result: list[Fragment] = []
    requested = set(VERSION.findall(question))
    tokenize = tokenize or (lambda text: re.findall(r"\w+", text.casefold()))
    ordered = (
        _prioritize_versions(passages, requested)
        if len(requested) > 1
        else _complementary_order(question, passages, tokenize)
    )
    for hit in ordered:
        section = (hit.doc_id, hit.section)
        if sections.get(section, 0) >= 2:
            continue
        known = {fragment.chunk_id for fragment in result}
        group = [
            fragment
            for fragment in _evidence_group(question, hit)
            if fragment.chunk_id not in known
        ]
        if not group:
            continue
        sections[section] = sections.get(section, 0) + 1
        # Every eligible primary already passed version and relevance checks.
        # Additional parent sources must not displace it when the budget is small.
        result.extend(group[: limit - len(result)])
        if len(result) >= limit:
            break
    for passage in result:
        requested.difference_update(VERSION.findall(version_context(passage, passage.text)))
    return EvidenceSet(()) if requested else EvidenceSet(tuple(result))


def version_context(fragment: Fragment, text: str) -> str:
    """Match the same metadata and bounded text displayed with a source."""
    return f"{fragment.doc_title} {fragment.section or ''} {excerpt(text, 300)}"
