"""Local immutable blobs keyed by content, separate from document identity."""

import hashlib
import re
from pathlib import Path
from uuid import uuid4


class Originals:
    """Store originals atomically before a transaction references their hash."""

    def __init__(self, db_path: Path) -> None:
        """Locate the content-addressed original store beside its database."""
        self.root = db_path.with_name(db_path.name + ".originals")

    def path(self, digest: str) -> Path:
        """Resolve only canonical content digests under the managed directory."""
        if not re.fullmatch("[0-9a-f]{64}", digest):
            raise ValueError("Invalid content digest")
        return self.root / digest

    def put(self, raw: bytes, expected: str | None = None) -> str:
        """Write a value to durable local storage."""
        digest = hashlib.sha256(raw).hexdigest()
        if expected and digest != expected:
            raise ValueError("Source changed during conversion")
        self.root.mkdir(parents=True, exist_ok=True)
        target = self.path(digest)
        if not target.is_file() or hashlib.sha256(target.read_bytes()).hexdigest() != digest:
            temp = self.root / uuid4().hex
            try:
                temp.write_bytes(raw)
                temp.replace(target)
            finally:
                temp.unlink(missing_ok=True)
        return digest
