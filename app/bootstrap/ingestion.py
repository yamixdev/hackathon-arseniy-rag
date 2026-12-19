"""Prepare a complete source directory before importing any documents."""

import json
import time
from datetime import date
from pathlib import Path

from app.application.ingestion import prepare_batch
from app.domain.access import parse_visibility
from app.domain.documents import Period, corpus
from app.infrastructure.index_models import IndexedDocument
from app.infrastructure.parsing.converter import ConversionOptions, CorpusConverter
from app.infrastructure.parsing.index_export import export_documents
from app.infrastructure.parsing.inventory import build_manifest, write_json
from app.infrastructure.persistence.sqlite.database import Database
from app.infrastructure.persistence.sqlite.documents import Documents
from app.infrastructure.storage.originals import Originals
from app.infrastructure.storage.snapshots import Snapshots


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
    snapshots = Snapshots(workdir)
    if db_path.is_file():
        database = Database(db_path)
        database.initialize()
        active_snapshot = Documents(database).active_snapshot(corpus_id)
        if active_snapshot is not None:
            snapshots.project(Path(active_snapshot))
    companies = parse_visibility(visibility)
    state_manifest = workdir / "corpus-manifest.json"
    reviewed = workdir / "published-manifest.json"
    previous = {}
    baseline = reviewed if reviewed.exists() else state_manifest
    if baseline.exists():
        previous = json.loads(baseline.read_text(encoding="utf-8"))
    override = manifest_path or source / "corpus-manifest.json"
    if override.exists():
        edits = json.loads(override.read_text(encoding="utf-8"))
        previous = merge_manifest(previous, edits)
    elif manifest_path is not None:
        raise FileNotFoundError(manifest_path)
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
    for entry in manifest["documents"]:
        metadata = IndexedDocument.model_validate({**entry, "chunks": [{"text": "metadata only"}]})
        Period(metadata.valid_from or date.min, metadata.valid_to)
    snapshot = snapshots.prepare()
    converted = snapshot / "converted"
    converter = CorpusConverter(
        converted, options or ConversionOptions(), cache_root=workdir / "parsing-cache"
    )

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
    documents = export_documents(manifest, converted, source)
    write_json(
        snapshot / "index.json", [document.model_dump(mode="json") for document in documents]
    )
    write_json(snapshot / "manifest.json", manifest)
    originals = Originals(db_path)
    for doc in documents:
        originals.put((source / doc.source_path).read_bytes(), doc.content_hash)
    database = Database(db_path)
    database.initialize()
    count = Documents(database).import_documents(
        documents,
        if_empty=False,
        source_root=str(source),
        corpus_id=corpus_id,
        snapshot_path=str(snapshot),
    )
    snapshots.project(snapshot)
    summary = {
        "documents": count,
        "chunks": sum(len(document.chunks) for document in documents),
        "cached": sum(1 for item in results if item["cached"]),
        "elapsed_seconds": round(time.monotonic() - started, 3),
    }
    write_json(workdir / "ingestion-report.json", summary)
    print(f"Corpus ready: {summary}", flush=True)
    return summary


def merge_manifest(published: dict, overrides: dict) -> dict:
    """Apply explicit fields while retaining reviewed entries absent from a sidecar."""
    records = {item["source_path"]: dict(item) for item in published.get("documents", [])}
    by_id = {item.get("id"): item["source_path"] for item in records.values() if item.get("id")}
    for edit in overrides.get("documents", []):
        path = edit["source_path"]
        old_path = by_id.get(edit.get("id"), path)
        current = records.pop(old_path, {}) if old_path != path else records.get(path, {})
        current = {**current, **edit}
        if "visibility" in edit:
            current.pop("default_visibility", None)
        records[path] = current
    return {"documents": list(records.values())}
