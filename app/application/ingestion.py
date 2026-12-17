"""Strict batch policy shared by folder preparation and publication."""

from collections.abc import Callable, Sequence
from time import monotonic
from typing import Protocol

from app.domain.access import visibility


class Converter(Protocol):
    """Report the conversion outcome without publishing the index."""

    def __call__(self, entry: dict) -> dict: ...


def prepare_batch(
    entries: Sequence[dict], convert: Converter, report: Callable[[dict], None]
) -> list[dict]:
    """Validate metadata before running expensive parsers. Never publish partial results."""
    started = monotonic()
    if not entries or len({entry["id"] for entry in entries}) != len(entries):
        raise ValueError("Empty batch or duplicate IDs")
    for entry in entries:
        visibility(entry["visibility"])
    results = []
    for entry in entries:
        try:
            result = convert(entry)
        except Exception as exc:  # noqa: BLE001 - record every failed document before aborting
            result = {
                "source_path": entry["source_path"],
                "status": "error",
                "error": type(exc).__name__,
            }
        results.append(result)
    report({"documents": results, "elapsed_seconds": round(monotonic() - started, 3)})
    if any(item["status"] != "success" for item in results):
        raise ValueError("Corpus conversion is incomplete; inspect converted/report.json")
    return results
