"""Managed artifact layout and physical erasure independent of SQL transactions."""

import re
from collections.abc import Sequence
from pathlib import Path

from app.application.maintenance import RetiredArtifacts
from app.infrastructure.cache.uploads import UploadedContentCache
from app.infrastructure.storage.originals import Originals
from app.infrastructure.storage.snapshots import Snapshots


class LocalArtifactFiles:
    """Erase only managed originals, extractions and retained source projections."""

    def __init__(self, originals: Originals, extracted: UploadedContentCache) -> None:
        """Bind file stores without depending on a document repository."""
        self.originals, self.extracted = originals, extracted

    def digests(self) -> list[str]:
        """Ignore temporary or unrelated filenames when collecting canonical originals."""
        return [
            path.name
            for path in self.originals.root.glob("*")
            if path.is_file() and re.fullmatch("[0-9a-f]{64}", path.name)
        ]

    def purge_document(self, item: RetiredArtifacts) -> None:
        """Erase one source from managed snapshots and compatibility projections."""
        Snapshots(Path(item.snapshot_path).parent.parent).purge_document(
            item.doc_id, item.source_path
        )

    def remove_digest(self, digest: str, artifacts: Sequence[RetiredArtifacts]) -> None:
        """Idempotently erase an unreferenced original and all retained cache versions."""
        self.originals.path(digest).unlink(missing_ok=True)
        self.extracted.remove(digest)
        roots = {Path(item.snapshot_path).parent.parent for item in artifacts}
        for root in roots:
            Snapshots(root).purge_cache(digest)
