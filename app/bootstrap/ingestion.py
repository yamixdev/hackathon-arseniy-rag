"""Compose the strict folder import without embedding its execution policy."""

from pathlib import Path

from app.application.ingestion import FolderState, ImportCorpus
from app.bootstrap.maintenance import artifact_collector
from app.domain.access import parse_visibility
from app.infrastructure.parsing.converter import ConversionOptions, CorpusConverter
from app.infrastructure.parsing.folder import FolderPublisher, FolderSource
from app.infrastructure.persistence.sqlite.database import Database
from app.infrastructure.persistence.sqlite.documents import Documents
from app.infrastructure.persistence.sqlite.publication import SQLiteCorpusPublication
from app.infrastructure.storage.originals import Originals

__all__ = ["CorpusConverter", "ingest_directory", "parse_visibility"]


def ingest_directory(
    source: Path,
    workdir: Path,
    db_path: Path,
    *,
    corpus_id: str = "default",
    visibility: str = "shared",
    manifest_path: Path | None = None,
    options: ConversionOptions | None = None,
    force: bool = False,
) -> dict:
    """Run the same strict import policy for CLI and startup."""
    database = Database(db_path)
    publication = SQLiteCorpusPublication(database, corpus_id, str(source.resolve()))
    documents = Documents(database)
    collect = artifact_collector(database).collect

    def recover() -> str | None:
        """Prepare existing storage and retry offline erasure before projecting its pointer."""
        if not db_path.is_file():
            return None
        database.initialize()
        collect()
        return publication.active_snapshot(corpus_id)

    def restrict(entries: list[dict]) -> None:
        """Initialize existing storage before applying reviewed access restrictions."""
        if db_path.is_file():
            database.initialize()
            documents.restrict_access(corpus_id, entries)

    adapter = FolderSource(
        source,
        workdir,
        Originals(db_path).put,
        FolderState(recover, restrict),
        corpus_id=corpus_id,
        visibility=visibility,
        manifest_path=manifest_path,
        options=options,
        force=force,
    )
    return ImportCorpus(adapter, FolderPublisher(publication.publish, collect)).run()
