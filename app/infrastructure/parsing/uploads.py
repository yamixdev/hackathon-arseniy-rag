"""Fast parsers for trusted interactive uploads."""

import re
from io import BytesIO
from pathlib import PurePosixPath

from pypdf import PdfReader

from app.infrastructure.index_models import IndexedChunk

MAX_PDF_PAGES = 500
MAX_PDF_TEXT = 2_000_000

HEADING = re.compile(r"^\s{0,3}#{1,6}\s+(.+?)\s*#*\s*$")


def text_chunks(text: str, page: int | None = None) -> list[IndexedChunk]:
    """Split at headings and preserve line ranges and page numbers."""
    chunks = []

    def append_section(lines: list[tuple[int, str]], title: str | None, heading_line: int) -> None:
        """Emit overlapping word windows, including standalone headings."""
        words = [(n, word) for n, line in lines for word in line.split()]
        if not words and title:
            words = [(heading_line, word) for word in title.split()]
        for start in range(0, len(words), 250):
            span = words[start : start + 280]
            chunks.append(
                IndexedChunk(
                    text=" ".join(word for _, word in span),
                    section=title,
                    page=page,
                    locator=f"lines:{span[0][0]}-{span[-1][0]}",
                )
            )
            if start + 280 >= len(words):
                break

    section = None
    heading_line = 1
    lines = []
    for number, line in enumerate(text.splitlines(), 1):
        heading = HEADING.match(line)
        if heading:
            append_section(lines, section, heading_line)
            section = heading[1][:500]
            heading_line = number
            lines = []
        else:
            lines.append((number, line))
    append_section(lines, section, heading_line)
    return chunks


def _pdf(raw: bytes) -> tuple[list[IndexedChunk], int | None]:
    reader = PdfReader(BytesIO(raw))
    pages = len(reader.pages)
    if pages > MAX_PDF_PAGES:
        raise ValueError("Too many PDF pages")
    chunks = []
    size = 0
    for number, page in enumerate(reader.pages, 1):
        text = page.extract_text()
        size += len(text)
        if size > MAX_PDF_TEXT:
            raise ValueError("PDF text limit exceeded")
        if not text.strip() and (page.get_contents() is not None or "/Annots" in page):
            raise ValueError("Unreadable PDF page. Import via OCR.")
        chunks.extend(text_chunks(text, page=number))
    return chunks, pages


def _text(raw: bytes) -> tuple[list[IndexedChunk], int | None]:
    return text_chunks(raw.decode("utf-8-sig")), None


PARSERS = {".pdf": _pdf, ".md": _text, ".txt": _text}


def parse_upload(filename: str, raw: bytes) -> tuple[list[IndexedChunk], int | None]:
    """Fail the complete document when a nonempty page is unreadable."""
    chunks, pages = PARSERS[PurePosixPath(filename).suffix.lower()](raw)
    if not chunks:
        raise ValueError("No searchable text")
    return chunks, pages
