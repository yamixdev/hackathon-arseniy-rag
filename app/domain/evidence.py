"""Exact dotted identifiers in source evidence."""

import re

VERSION = re.compile(r"(?<![\d.])\d+(?:\.\d+)+(?!\d|\.\d)")


def matches_version(question: str, text: str) -> bool:
    """Reject passages citing none of the requested dotted versions."""
    requested = set(VERSION.findall(question))
    return not requested or bool(requested.intersection(VERSION.findall(text)))


def focus(text: str, question: str, limit: int = 3600) -> str:
    """Keep the strongest literal match near the beginning of a long passage."""
    if len(text) <= 300:
        return text
    terms = sorted(set(re.findall(r"[\w.-]+", question)), key=lambda t: (-len(t), t))
    for term in VERSION.findall(question) + terms:
        if len(term) < 2:
            continue
        hit = re.search(re.escape(term), text, re.IGNORECASE)
        if hit:
            if hit.end() <= 260:
                return text[:limit]
            start = max(0, hit.start() - 110)
            return "…" + text[start : start + limit - 1]
    return text[:limit]
