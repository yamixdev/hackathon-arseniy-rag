"""Compose the strict folder import without embedding its execution policy."""

from pathlib import Path

from app.application.ingestion import ImportCorpus
from app.bootstrap.maintenance import artifact_collector
from app.domain.access import parse_visibility
from app.infrastructure.parsing.converter import ConversionOptions, CorpusConverter
from app.infrastructure.parsing.folder import FolderPublisher, FolderSource
from app.infrastructure.persistence.sqlite.database import Database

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
    collect = artifact_collector(Database(db_path)).collect
    adapter = FolderSource(
        source,
        workdir,
        db_path,
        collect=collect,
        corpus_id=corpus_id,
        visibility=visibility,
        manifest_path=manifest_path,
        options=options,
        force=force,
    )
    return ImportCorpus(adapter, FolderPublisher(db_path, corpus_id, source, collect)).run()
