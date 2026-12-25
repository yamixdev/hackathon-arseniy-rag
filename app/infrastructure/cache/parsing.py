"""Validated content-addressed extraction cache independent of source identity."""

import json
import shutil
from pathlib import Path

from app.infrastructure.parsing.inventory import file_hash, write_json

ARTIFACTS = ("document.md", "document.docling.json", "blocks.json")


class ParsingCache:
    """Reuse only complete artifacts produced by compatible parser settings."""

    def __init__(self, root: Path) -> None:
        """Select the managed directory for compatible extraction artifacts."""
        self.root = root

    def valid(self, directory: Path, key: str) -> dict | None:
        """Reject missing, incomplete or modified cache entries."""
        try:
            metadata = json.loads((directory / "metadata.json").read_text(encoding="utf-8"))
            if (
                metadata["cache_key"] == key
                and metadata["status"] == "success"
                and metadata["complete"]
                and all(
                    file_hash(directory / name) == metadata["artifact_hashes"][name]
                    for name in ARTIFACTS
                )
            ):
                return metadata
        except (OSError, ValueError, KeyError, TypeError):
            pass
        return None

    def restore(self, directory: Path, key: str, record: dict) -> dict | None:
        """Copy reusable extraction while rebinding only source identity metadata."""
        cached = self.valid(self.root / key, key)
        if cached is None:
            return None
        directory.mkdir(parents=True, exist_ok=True)
        for name in ARTIFACTS:
            shutil.copyfile(self.root / key / name, directory / name)
        metadata = {**cached, **record}
        write_json(directory / "metadata.json", metadata)
        return metadata

    def save(self, directory: Path, key: str) -> None:
        """Publish a complete cache entry after validating its checksums."""
        if self.valid(directory, key) is None:
            return
        target = self.root / key
        target.mkdir(parents=True, exist_ok=True)
        for name in (*ARTIFACTS, "metadata.json"):
            shutil.copyfile(directory / name, target / name)
