"""Bound the lifetime of PDF parsing in an isolated child process."""

import hashlib
import sys
from collections.abc import Callable
from pathlib import PurePosixPath
from typing import Protocol

from pydantic import TypeAdapter

from app.application.jobs import Job
from app.domain.content import ExtractedDocument
from app.infrastructure.index_models import IndexedChunk
from app.infrastructure.jobs.process import run_bounded
from app.infrastructure.parsing.uploads import PARSERS, chunk_content
from app.infrastructure.storage.originals import Originals

_output = TypeAdapter(ExtractedDocument)


class ExtractionCache(Protocol):
    """The extraction operations consumed by a worker, independent of cache location."""

    def get(self, digest: str, suffix: str) -> ExtractedDocument | None:
        """Return compatible parser-neutral content when available."""
        ...

    def put(self, digest: str, suffix: str, content: ExtractedDocument) -> None:
        """Retain verified parser-neutral content before chunking."""
        ...


class UploadHandler:
    """Read a verified original and publish its parsed fragments once."""

    def __init__(
        self,
        publish: Callable[[str, list[IndexedChunk], int | None, str], None],
        originals: Originals,
        cache: ExtractionCache,
    ) -> None:
        """Bind publication and extraction storage without observing repository internals."""
        self.publish = publish
        self.originals = originals
        self.cache = cache

    def __call__(self, job: Job) -> None:
        """Verify the original, execute the registered parser and publish once."""
        digest = job.payload["digest"]
        raw = self.originals.path(digest).read_bytes()
        if hashlib.sha256(raw).hexdigest() != digest:
            raise ValueError("Invalid source checksum")
        filename = job.payload["filename"]
        suffix = PurePosixPath(filename).suffix.casefold()
        content = self.cache.get(digest, suffix)
        if content is None:
            content = self.extract(filename, raw)
            self.cache.put(digest, suffix, content)
        chunks, pages = chunk_content(content)
        self.publish(job.id, chunks, pages, job.payload["corpus_id"])

    def extract(self, filename: str, raw: bytes) -> ExtractedDocument:
        """Execute the registered extraction capability with bounded PDF isolation."""
        if PARSERS.needs_process(filename):
            result = run_bounded(
                [sys.executable, "-m", "app.infrastructure.jobs.parser", filename], raw, timeout=90
            )
            return _output.validate_json(result)
        else:
            return PARSERS.extract(filename, raw)


if __name__ == "__main__":
    sys.stdout.buffer.write(
        _output.dump_json(PARSERS.extract(sys.argv[1], sys.stdin.buffer.read()))
    )
