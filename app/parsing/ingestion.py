"""Prepare a complete source directory before importing any documents."""

import json
import time
from pathlib import Path
from typing import Literal

from pydantic import TypeAdapter

from app.db.database import Database
from app.db.documents import Documents
from app.parsing.converter import ConversionOptions, CorpusConverter
from app.parsing.index_export import export_documents
from app.parsing.inventory import build_manifest, write_json
from app.schemas.ask import CompanyId


def parse_visibility(value: str) -> list[str]:
    """Validate comma-separated companies against the existing API schema."""
    values = list(dict.fromkeys(item.strip() for item in value.split(",") if item.strip()))
    if not values:
        raise ValueError("Document visibility must contain at least one company or shared")
    if "shared" in values and len(values) > 1:
        raise ValueError("Use shared by itself or list the companies that can access the document")
    return TypeAdapter(list[CompanyId | Literal["shared"]]).validate_python(values)


def ingest_directory(
    source: Path,
    workdir: Path,
    db_path: Path,
    *,
    visibility: str = "shared",
    manifest_path: Path | None = None,
    options: ConversionOptions | None = None,
    force: bool = False,
) -> dict:
    """Inspect, convert, validate and atomically import a folder, retaining caches."""
    started = time.monotonic()
    source = source.resolve()
    workdir = workdir.resolve()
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
    if manifest["errors"] or not manifest["documents"]:
        raise ValueError(f"Empty or unreadable corpus; inspect {state_manifest}")
    # Validate metadata before loading potentially expensive OCR models.
    for entry in manifest["documents"]:
        parse_visibility(",".join(entry["visibility"]))
    converter = CorpusConverter(workdir / "converted", options or ConversionOptions())
    results = []
    for entry in manifest["documents"]:
        try:
            result = converter.convert(
                source / entry["source_path"],
                source,
                force=force,
                verified_blank_pages=tuple(entry.get("verified_blank_pages", [])),
            )
            print(
                f"{entry['source_path']}: {result['status']}; cached={result['cached']}",
                flush=True,
            )
        except Exception as exc:  # noqa: BLE001 - report the batch before refusing its import
            result = {"source_path": entry["source_path"], "status": "error", "error": str(exc)}
            print(f"{entry['source_path']}: error: {exc}", flush=True)
        results.append(result)
    report = {
        "documents": results,
        "elapsed_seconds": round(time.monotonic() - started, 3),
    }
    write_json(workdir / "converted" / "report.json", report)
    if any(item["status"] != "success" for item in results):
        raise ValueError(
            f"Corpus conversion is incomplete; inspect {workdir / 'converted/report.json'}"
        )
    documents = export_documents(manifest, workdir / "converted", source)
    write_json(workdir / "index.json", [document.model_dump(mode="json") for document in documents])
    database = Database(db_path)
    database.initialize()
    count = Documents(database).import_documents(documents, if_empty=False, source_root=str(source))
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
