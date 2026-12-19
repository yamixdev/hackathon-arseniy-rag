"""Retain versioned parser-neutral extraction separately from uploaded originals."""

import hashlib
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
        self.root = database_path.with_name(database_path.name + ".extracted")

    def _path(self, digest: str, suffix: str) -> Path:
        Originals(self.root).path(digest)
        configuration = f"1:{suffix.casefold()}:{version('pypdf')}"
        key = hashlib.sha256(configuration.encode()).hexdigest()[:16]
        return self.root / f"{digest}-{key}.json"

    def get(self, digest: str, suffix: str) -> ExtractedDocument | None:
        """Read a compatible extraction without requiring a parser instance."""
        path = self._path(digest, suffix)
        try:
            return _codec.validate_json(path.read_bytes())
        except (OSError, ValueError):
            return None

    def put(self, digest: str, suffix: str, content: ExtractedDocument) -> None:
        """Replace only the managed extraction atomically."""
        path = self._path(digest, suffix)
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_name(uuid4().hex)
        try:
            temporary.write_bytes(_codec.dump_json(content))
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)

    def remove(self, digest: str) -> None:
        """Erase all parser versions after the last original reference disappears."""
        Originals(self.root).path(digest)
        for path in self.root.glob(f"{digest}-*.json"):
            path.unlink()
