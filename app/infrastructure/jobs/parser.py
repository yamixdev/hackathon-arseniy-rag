"""Bound the lifetime of PDF parsing in an isolated child process."""

import hashlib
import sys
from pathlib import PurePosixPath

from pydantic import TypeAdapter

from app.application.jobs import Job
from app.domain.content import ExtractedDocument
from app.infrastructure.cache.uploads import UploadedContentCache
from app.infrastructure.jobs.process import run_bounded
from app.infrastructure.parsing.uploads import PARSERS, chunk_content
from app.infrastructure.persistence.sqlite.documents import Documents
from app.infrastructure.storage.originals import Originals

_output = TypeAdapter(ExtractedDocument)


class UploadHandler:
    """Read a verified original and publish its parsed fragments once."""

    def __init__(self, documents: Documents, originals: Originals) -> None:
        """Bind original storage and the repository that publishes completed uploads."""
        self.documents = documents
        self.originals = originals

    def __call__(self, job: Job) -> None:
        """Verify the original, execute the registered parser and publish once."""
        digest = job.payload["digest"]
        raw = self.originals.path(digest).read_bytes()
        if hashlib.sha256(raw).hexdigest() != digest:
            raise ValueError("Invalid source checksum")
        filename = job.payload["filename"]
        cache = UploadedContentCache(self.documents.db.path)
        suffix = PurePosixPath(filename).suffix.casefold()
        content = cache.get(digest, suffix)
        if content is None:
            content = self.extract(filename, raw)
            cache.put(digest, suffix, content)
        chunks, pages = chunk_content(content)
        self.documents.finish_upload(job.id, chunks, pages, job.payload["corpus_id"])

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
