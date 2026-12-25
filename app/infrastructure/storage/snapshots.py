"""Immutable prepared files with repairable compatibility projections."""

import json
import shutil
from pathlib import Path
from uuid import uuid4

from app.infrastructure.parsing.inventory import write_json


class Snapshots:
    """Keep the authoritative publication intact when a process stops during projection."""

    def __init__(self, workdir: Path) -> None:
        """Bind the managed snapshot root without modifying an active publication."""
        self.workdir = workdir

    def prepare(self) -> Path:
        """Create a writable attempt seeded from the last compatible parsing cache."""
        target = self.workdir / "snapshots" / uuid4().hex
        existing = self.workdir / "converted"
        if existing.is_dir():
            shutil.copytree(existing, target / "converted")
        else:
            (target / "converted").mkdir(parents=True)
        return target

    def project(self, snapshot: Path) -> None:
        """Repair public files from a committed immutable snapshot."""
        snapshot = snapshot.resolve()
        root = (self.workdir / "snapshots").resolve()
        if not snapshot.is_relative_to(root):
            raise ValueError("Snapshot must be inside the managed snapshot directory")
        active = self.workdir / "converted"
        replacement = self.workdir / ("projection-" + uuid4().hex)
        shutil.copytree(snapshot / "converted", replacement)
        if active.exists():
            active.rename(self.workdir / ("previous-" + uuid4().hex))
        replacement.rename(active)
        for source, target in (
            ("index.json", "index.json"),
            ("manifest.json", "published-manifest.json"),
        ):
            write_json(
                self.workdir / target, json.loads((snapshot / source).read_text(encoding="utf-8"))
            )

    def _remove_tree(self, target: Path) -> None:
        """Delete only an explicitly checked child of the managed directory."""
        resolved = target.resolve()
        root = self.workdir.resolve()
        if resolved == root or not resolved.is_relative_to(root):
            raise ValueError("Artifact path escapes managed storage")
        if target.is_dir():
            shutil.rmtree(target)

    def purge_document(self, doc_id: str, source_path: str) -> None:
        """Erase a deleted document from retained managed snapshots while offline."""
        from app.infrastructure.parsing.inventory import artifact_id

        identity = artifact_id(source_path)
        folders = [self.workdir / "converted", *self.workdir.glob("previous-*")]
        folders += list((self.workdir / "snapshots").glob("*/converted"))
        for folder in folders:
            self._remove_tree(folder / identity)
        indexes = [self.workdir / "index.json", *(self.workdir / "snapshots").glob("*/index.json")]
        for path in indexes:
            if path.exists():
                records = json.loads(path.read_text(encoding="utf-8"))
                write_json(path, [record for record in records if record["id"] != doc_id])
        manifests = [
            self.workdir / "published-manifest.json",
            self.workdir / "corpus-manifest.json",
            *(self.workdir / "snapshots").glob("*/manifest.json"),
        ]
        for path in manifests:
            if path.exists():
                manifest = json.loads(path.read_text(encoding="utf-8"))
                manifest["documents"] = [
                    entry for entry in manifest.get("documents", []) if entry.get("id") != doc_id
                ]
                write_json(path, manifest)

    def purge_cache(self, digest: str) -> None:
        """Erase unreferenced extracted content even when its cache key differs."""
        for metadata_path in (self.workdir / "parsing-cache").glob("*/metadata.json"):
            metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
            if metadata.get("sha256") == digest:
                self._remove_tree(metadata_path.parent)
