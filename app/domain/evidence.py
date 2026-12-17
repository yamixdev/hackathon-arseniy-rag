"""Exact dotted identifiers in source evidence."""

import re

VERSION = re.compile(r"(?<![\d.])\d+(?:\.\d+)+(?!\d|\.\d)")


def matches_version(question: str, text: str) -> bool:
    """Reject passages citing none of the requested dotted versions."""
    requested = set(VERSION.findall(question))
    return not requested or bool(requested.intersection(VERSION.findall(text)))
