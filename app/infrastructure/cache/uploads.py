"""Retain versioned parser-neutral extraction separately from uploaded originals."""

import hashlib
import json
from importlib.metadata import version
from pathlib import Path
from uuid import uuid4

from pydantic import TypeAdapter

from app.domain.content import ExtractedDocument
from app.infrastructure.storage.originals import Originals

_codec = TypeAdapter(ExtractedDocument)


class UploadedContentCache:
    """Reuse extraction while permitting a new chunking strategy without parsing again."""

    def __init__(self, database_path: Path) -> None:
        """Keep uploaded extraction beside its database in an independent directory."""
        self.root = database_path.with_name(database_path.name + ".extracted")

    def _path(self, digest: str, suffix: str) -> Path:
        """Derive the extraction cache key from source digest, format and parser version."""
        Originals(self.root).path(digest)
        configuration = f"1:{suffix.casefold()}:{version('pypdf')}"
        key = hashlib.sha256(configuration.encode()).hexdigest()[:16]
        return self.root / f"{digest}-{key}.json"

    def get(self, digest: str, suffix: str) -> ExtractedDocument | None:
        """Read a compatible extraction without requiring a parser instance."""
        path = self._path(digest, suffix)
        try:
            envelope = json.loads(path.read_bytes())
            payload = envelope["content"].encode("utf-8")
            if hashlib.sha256(payload).hexdigest() != envelope["sha256"]:
                return None
            return _codec.validate_json(payload)
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            return None

    def put(self, digest: str, suffix: str, content: ExtractedDocument) -> None:
        """Replace only the managed extraction atomically."""
        path = self._path(digest, suffix)
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_name(uuid4().hex)
        try:
            payload = _codec.dump_json(content)
            envelope = {
                "sha256": hashlib.sha256(payload).hexdigest(),
                "content": payload.decode("utf-8"),
            }
            temporary.write_text(json.dumps(envelope, ensure_ascii=False), encoding="utf-8")
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)

    def remove(self, digest: str) -> None:
        """Erase all parser versions after the last original reference disappears."""
        Originals(self.root).path(digest)
        for path in self.root.glob(f"{digest}-*.json"):
            path.unlink()
