"""Compose offline document erasure from independent SQL and filesystem adapters."""

from app.application.maintenance import ArtifactCollector, PurgeDocument
from app.infrastructure.cache.uploads import UploadedContentCache
from app.infrastructure.persistence.sqlite.database import Database
from app.infrastructure.persistence.sqlite.documents import Documents
from app.infrastructure.persistence.sqlite.garbage import SQLiteGarbageStore
from app.infrastructure.storage.artifacts import LocalArtifactFiles
from app.infrastructure.storage.originals import Originals


def artifact_collector(database: Database) -> ArtifactCollector:
    """Build the offline collector without passing storage internals to callers."""
    return ArtifactCollector(
        SQLiteGarbageStore(database),
        LocalArtifactFiles(Originals(database.path), UploadedContentCache(database.path)),
    )


def purge_document(database: Database, doc_id: str, corpus_id: str = "default") -> bool:
    """Compose logical erasure and retryable physical cleanup for stopped writers."""
    return PurgeDocument(
        Documents(database).purge_record, artifact_collector(database).collect
    ).run(doc_id, corpus_id)
