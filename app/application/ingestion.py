"""Strict batch policy shared by folder preparation and publication."""

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from time import monotonic
from typing import Protocol

from app.domain.access import visibility


@dataclass(frozen=True)
class FolderState:
    """Scoped recovery and access operations supplied to local folder preparation."""

    recover: Callable[[], str | None]
    restrict: Callable[[list[dict]], None]


class Converter(Protocol):
    """Report the conversion outcome without publishing the index."""

    def __call__(self, entry: dict) -> dict:
        """Convert one source and return its explicit completeness outcome."""
        ...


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


class PreparedCorpus[T]:
    """Validated documents and the durable file-set identifier prepared for publication."""

    def __init__(self, documents: tuple[T, ...], snapshot: str, chunks: int) -> None:
        """Retain the validated document set and its durable snapshot identity."""
        self.documents = documents
        self.snapshot = snapshot
        self.chunks = chunks


class CorpusSource[T](Protocol):
    """External preparation steps used by the strict import scenario."""

    def review(self) -> list[dict]:
        """Validate source metadata before expensive external processing."""
        ...

    def convert(self, entry: dict) -> dict:
        """Extract reusable content without modifying the active publication."""
        ...

    def report(self, report: dict) -> None:
        """Persist diagnostics for the current preparation attempt."""
        ...

    def stage(self) -> PreparedCorpus[T]:
        """Prepare immutable artifacts independently of the active index."""
        ...

    def activate(self, prepared: PreparedCorpus[T], summary: dict) -> None:
        """Project the file set only after its publication was committed."""
        ...


class CorpusPublisher[T](Protocol):
    """Commit a complete prepared corpus with its immutable snapshot reference."""

    def publish(self, prepared: PreparedCorpus[T]) -> int:
        """Commit all prepared records and their immutable snapshot reference."""
        ...


class ImportCorpus[T]:
    """Own the order that prevents incomplete conversion from reaching publication."""

    def __init__(self, source: CorpusSource[T], publisher: CorpusPublisher[T]) -> None:
        """Bind preparation and publication boundaries for one strict corpus import."""
        self.source = source
        self.publisher = publisher

    def run(self) -> dict:
        """Review, prepare, commit and expose a complete snapshot."""
        started = monotonic()
        entries = self.source.review()
        results = prepare_batch(entries, self.source.convert, self.source.report)
        prepared = self.source.stage()
        count = self.publisher.publish(prepared)
        summary = {
            "documents": count,
            "chunks": prepared.chunks,
            "cached": sum(bool(item.get("cached")) for item in results),
            "elapsed_seconds": round(monotonic() - started, 3),
        }
        self.source.activate(prepared, summary)
        return summary
