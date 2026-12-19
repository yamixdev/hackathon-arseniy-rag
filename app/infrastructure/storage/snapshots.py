"""Immutable prepared files with repairable compatibility projections."""

import json
import shutil
from pathlib import Path
from uuid import uuid4

from app.infrastructure.parsing.inventory import write_json


class Snapshots:
    """Keep the authoritative publication intact when a process stops during projection."""

    def __init__(self, workdir: Path) -> None:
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
