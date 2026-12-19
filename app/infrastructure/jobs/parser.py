"""Bound the lifetime of PDF parsing in an isolated child process."""

import hashlib
import subprocess
import sys

from pydantic import TypeAdapter

from app.application.jobs import Job
from app.infrastructure.index_models import IndexedChunk
from app.infrastructure.parsing.uploads import PARSERS, parse_upload
from app.infrastructure.persistence.sqlite.documents import Documents
from app.infrastructure.storage.originals import Originals

_output = TypeAdapter(tuple[list[IndexedChunk], int | None])


class UploadHandler:
    """Read a verified original and publish its parsed fragments once."""

    def __init__(self, documents: Documents, originals: Originals) -> None:
        self.documents = documents
        self.originals = originals

    def __call__(self, job: Job) -> None:
        """Verify the original, execute the registered parser and publish once."""
        digest = job.payload["digest"]
        raw = self.originals.path(digest).read_bytes()
        if hashlib.sha256(raw).hexdigest() != digest:
            raise ValueError("Invalid source checksum")
        filename = job.payload["filename"]
        if PARSERS.needs_process(filename):
            result = subprocess.run(
                [sys.executable, "-m", "app.infrastructure.jobs.parser", filename],
                input=raw,
                capture_output=True,
                timeout=90,
                check=True,
            )
            chunks, pages = _output.validate_json(result.stdout)
        else:
            chunks, pages = parse_upload(filename, raw)
        self.documents.finish_upload(job.id, chunks, pages, job.payload["corpus_id"])


if __name__ == "__main__":
    sys.stdout.buffer.write(_output.dump_json(parse_upload(sys.argv[1], sys.stdin.buffer.read())))
