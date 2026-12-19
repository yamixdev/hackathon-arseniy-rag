"""Prepare a complete source directory before importing any documents."""

import json
import time
from pathlib import Path

from app.application.ingestion import prepare_batch
from app.domain.access import parse_visibility
from app.domain.documents import corpus
from app.infrastructure.parsing.converter import ConversionOptions, CorpusConverter
from app.infrastructure.parsing.index_export import export_documents
from app.infrastructure.parsing.inventory import build_manifest, write_json
from app.infrastructure.persistence.sqlite.database import Database
from app.infrastructure.persistence.sqlite.documents import Documents
from app.infrastructure.storage.originals import Originals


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
    """Inspect, convert, validate and atomically import a folder, retaining caches."""
    started = time.monotonic()
    source = source.resolve()
    workdir = workdir.resolve()
    if corpus_id != "default":
        workdir = workdir / "corpora" / corpus(corpus_id)
    if not source.is_dir():
        raise ValueError(f"Documents directory does not exist: {source}")
    if workdir.is_relative_to(source) or source.is_relative_to(workdir):
        raise ValueError("Documents and ingestion state directories must be separate")
    companies = parse_visibility(visibility)
    state_manifest = workdir / "corpus-manifest.json"
    reviewed = workdir / "published-manifest.json"
    selected_manifest = manifest_path
    if selected_manifest is None:
        sidecar = source / "corpus-manifest.json"
        selected_manifest = (
            sidecar if sidecar.exists() else (reviewed if reviewed.exists() else state_manifest)
        )
    previous = {}
    if manifest_path is not None or selected_manifest.exists():
        previous = json.loads(selected_manifest.read_text(encoding="utf-8"))
    manifest = build_manifest(source, previous, default_visibility=companies)
    write_json(state_manifest, manifest)
    if db_path.is_file():
        existing = Database(db_path)
        existing.initialize()
        Documents(existing).restrict_access(
            corpus_id, [item for item in manifest["documents"] if "default_visibility" not in item]
        )
    if manifest["errors"] or not manifest["documents"]:
        raise ValueError(f"Empty or unreadable corpus; inspect {state_manifest}")
    converter = CorpusConverter(workdir / "converted", options or ConversionOptions())

    def convert(entry: dict) -> dict:
        """Apply verified blank-page exceptions for this source only."""
        return converter.convert(
            source / entry["source_path"],
            source,
            force=force,
            verified_blank_pages=tuple(entry.get("verified_blank_pages", [])),
        )

    results = prepare_batch(
        manifest["documents"],
        convert,
        lambda data: write_json(workdir / "converted" / "report.json", data),
    )
    documents = export_documents(manifest, workdir / "converted", source)
    write_json(workdir / "index.json", [document.model_dump(mode="json") for document in documents])
    originals = Originals(db_path)
    for doc in documents:
        originals.put((source / doc.source_path).read_bytes(), doc.content_hash)
    database = Database(db_path)
    database.initialize()
    count = Documents(database).import_documents(
        documents, if_empty=False, source_root=str(source), corpus_id=corpus_id
    )
    write_json(reviewed, manifest)
    summary = {
        "documents": count,
        "chunks": sum(len(document.chunks) for document in documents),
        "cached": sum(1 for item in results if item["cached"]),
        "elapsed_seconds": round(time.monotonic() - started, 3),
    }
    write_json(workdir / "ingestion-report.json", summary)
    print(f"Corpus ready: {summary}", flush=True)
    return summary
