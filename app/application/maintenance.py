"""Offline artifact erasure with durable retry boundaries independent of file layout."""

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class RetiredArtifacts:
    """One retired source and its managed publication reference awaiting erasure."""

    corpus_id: str
    doc_id: str
    source_path: str
    snapshot_path: str


class GarbageStore(Protocol):
    """Persist pending erasure separately from physical storage operations."""

    def enqueue(self, digests: Sequence[str]) -> None:
        """Retain discovered originals until their references have been checked."""
        ...

    def artifacts(self) -> list[RetiredArtifacts]:
        """Read pending retired sources without retaining a transaction."""
        ...

    def digests(self) -> list[str]:
        """Read the durable content erasure queue."""
        ...

    def referenced(self, digest: str) -> bool:
        """Protect content referenced by any current or historical document."""
        ...

    def acknowledge_artifact(self, item: RetiredArtifacts) -> None:
        """Forget a retired source only after all of its erasure steps succeed."""
        ...

    def acknowledge_digest(self, digest: str) -> None:
        """Complete a checked content entry without holding a filesystem lock."""
        ...


class ArtifactFiles(Protocol):
    """Erase managed files without exposing their layout to SQL adapters."""

    def digests(self) -> list[str]:
        """Find canonical original identifiers, ignoring unrelated files."""
        ...

    def purge_document(self, item: RetiredArtifacts) -> None:
        """Erase retained derived files belonging to one retired source."""
        ...

    def remove_digest(self, digest: str, artifacts: Sequence[RetiredArtifacts]) -> None:
        """Erase unreferenced originals and all associated extraction caches."""
        ...


class ArtifactCollector:
    """Retry offline erasure while publication and upload writers are stopped."""

    def __init__(self, store: GarbageStore, files: ArtifactFiles) -> None:
        """Bind independent durable bookkeeping and managed file operations."""
        self.store, self.files = store, files

    def collect(self) -> None:
        """Keep retry references until all dependent file operations have succeeded."""
        self.store.enqueue(self.files.digests())
        artifacts = self.store.artifacts()
        for item in artifacts:
            self.files.purge_document(item)
        for digest in self.store.digests():
            if not self.store.referenced(digest):
                self.files.remove_digest(digest, artifacts)
            self.store.acknowledge_digest(digest)
        for item in artifacts:
            self.store.acknowledge_artifact(item)


class PurgeDocument:
    """Commit logical erasure before running retryable offline physical cleanup."""

    def __init__(self, remove: Callable[[str, str], bool], collect: Callable[[], None]) -> None:
        """Bind record erasure and a separately composed offline collector."""
        self.remove, self.collect = remove, collect

    def run(self, doc_id: str, corpus_id: str = "default") -> bool:
        """Erase an already hidden record and retry any pending artifact cleanup."""
        changed = self.remove(doc_id, corpus_id)
        self.collect()
        return changed
