"""Prepare a complete source directory before importing any documents."""

import json
from collections.abc import Callable
from datetime import date
from pathlib import Path

import structlog

from app.application.ingestion import PreparedCorpus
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


class FolderSource:
    """Adapt local files, extraction and snapshot storage to the import scenario."""

    def __init__(
        self,
        source: Path,
        workdir: Path,
        db_path: Path,
        *,
        collect: Callable[[], None],
        corpus_id: str = "default",
        visibility: str = "shared",
        manifest_path: Path | None = None,
        options: ConversionOptions | None = None,
        force: bool = False,
    ) -> None:
        """Retain the folder, corpus and conversion settings without running parsers."""
        self.collect = collect
        self.source, self.workdir, self.db_path = source, workdir, db_path
        self.corpus_id, self.visibility = corpus_id, visibility
        self.manifest_path, self.options, self.force = manifest_path, options, force

    def review(self) -> list[dict]:
        """Recover the active view and validate all metadata before extraction."""
        self.source = self.source.resolve()
        self.workdir = self.workdir.resolve()
        if self.corpus_id != "default":
            self.workdir = self.workdir / "corpora" / corpus(self.corpus_id)
        if not self.source.is_dir():
            raise ValueError(f"Documents directory does not exist: {self.source}")
        if self.workdir.is_relative_to(self.source) or self.source.is_relative_to(self.workdir):
            raise ValueError("Documents and ingestion state directories must be separate")
        self.snapshots = Snapshots(self.workdir)
        self.recover()
        companies = parse_visibility(self.visibility)
        self.state_manifest = self.workdir / "corpus-manifest.json"
        self.reviewed = self.workdir / "published-manifest.json"
        previous = {}
        baseline = self.reviewed if self.reviewed.exists() else self.state_manifest
        if baseline.exists():
            previous = json.loads(baseline.read_text(encoding="utf-8"))
        override = self.manifest_path or self.source / "corpus-manifest.json"
        if override.exists():
            edits = json.loads(override.read_text(encoding="utf-8"))
            previous = merge_manifest(previous, edits)
        elif self.manifest_path is not None:
            raise FileNotFoundError(self.manifest_path)
        self.manifest = build_manifest(self.source, previous, default_visibility=companies)
        write_json(self.state_manifest, self.manifest)
        if self.db_path.is_file():
            existing = Database(self.db_path)
            existing.initialize()
            Documents(existing).restrict_access(
                self.corpus_id,
                [item for item in self.manifest["documents"] if "default_visibility" not in item],
            )
        if self.manifest["errors"] or not self.manifest["documents"]:
            raise ValueError(f"Empty or unreadable corpus; inspect {self.state_manifest}")
        for entry in self.manifest["documents"]:
            metadata = IndexedDocument.model_validate(
                {**entry, "chunks": [{"text": "metadata only"}]}
            )
            Period(metadata.valid_from or date.min, metadata.valid_to)
        self.snapshot = self.snapshots.prepare()
        self.converted = self.snapshot / "converted"
        self.converter = CorpusConverter(
            self.converted,
            self.options or ConversionOptions(),
            cache_root=self.workdir / "parsing-cache",
        )
        return self.manifest["documents"]

    def recover(self) -> None:
        """Restore compatibility views from the last durable publication pointer."""
        if self.db_path.is_file():
            database = Database(self.db_path)
            database.initialize()
            self.collect()
            active_snapshot = Documents(database).active_snapshot(self.corpus_id)
            if active_snapshot is not None:
                self.snapshots.project(Path(active_snapshot))

    def convert(self, entry: dict) -> dict:
        """Apply verified blank-page exceptions for this source only."""
        return self.converter.convert(
            self.source / entry["source_path"],
            self.source,
            force=self.force,
            verified_blank_pages=tuple(entry.get("verified_blank_pages", [])),
        )

    def stage(self) -> PreparedCorpus[IndexedDocument]:
        """Write a reusable immutable file set without changing the active index."""
        documents = export_documents(self.manifest, self.converted, self.source)
        write_json(
            self.snapshot / "index.json",
            [document.model_dump(mode="json") for document in documents],
        )
        write_json(self.snapshot / "manifest.json", self.manifest)
        originals = Originals(self.db_path)
        for doc in documents:
            originals.put((self.source / doc.source_path).read_bytes(), doc.content_hash)
        return PreparedCorpus(
            tuple(documents),
            str(self.snapshot),
            sum(len(document.chunks) for document in documents),
        )

    def report(self, report: dict) -> None:
        """Keep the last attempt diagnostics separate from the active snapshot."""
        write_json(self.workdir / "converted" / "report.json", report)

    def activate(self, prepared: PreparedCorpus[IndexedDocument], summary: dict) -> None:
        """Expose compatibility files only after the publisher commits."""
        self.snapshots.project(Path(prepared.snapshot))
        write_json(self.workdir / "ingestion-report.json", summary)
        print(f"Corpus ready: {summary}", flush=True)


class FolderPublisher:
    """Bind the prepared files to the same SQL transaction as the corpus."""

    def __init__(
        self, db_path: Path, corpus_id: str, source: Path, collect: Callable[[], None]
    ) -> None:
        """Bind the target database, corpus and diagnostic source directory."""
        self.collect = collect
        self.database = Database(db_path)
        self.corpus_id = corpus_id
        self.source = source

    def publish(self, prepared: PreparedCorpus[IndexedDocument]) -> int:
        """Commit the complete prepared set through the repository unit of work."""
        self.database.initialize()
        try:
            return Documents(self.database).import_documents(
                list(prepared.documents),
                if_empty=False,
                source_root=str(self.source.resolve()),
                corpus_id=self.corpus_id,
                snapshot_path=prepared.snapshot,
            )
        except Exception:
            # Publication may fail after staging blobs. Retain the original error if
            # storage is still unavailable; the next offline import retries collection.
            try:
                self.collect()
            except Exception as error:  # noqa: BLE001 - preserve the publication error
                structlog.get_logger().warning(
                    "original_collection_deferred", error=type(error).__name__
                )
            raise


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
