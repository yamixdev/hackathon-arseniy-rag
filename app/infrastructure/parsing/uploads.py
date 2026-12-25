"""Fast parsers for trusted interactive uploads."""

import re
from collections.abc import Callable
from io import BytesIO
from pathlib import PurePosixPath

from pypdf import PdfReader

from app.domain.content import ExtractedDocument, TextBlock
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


def _pdf(raw: bytes) -> ExtractedDocument:
    """Extract bounded text-bearing PDF pages and reject unreadable nonblank pages."""
    reader = PdfReader(BytesIO(raw))
    pages = len(reader.pages)
    if pages > MAX_PDF_PAGES:
        raise ValueError("Too many PDF pages")
    blocks = []
    size = 0
    for number, page in enumerate(reader.pages, 1):
        text = page.extract_text()
        size += len(text)
        if size > MAX_PDF_TEXT:
            raise ValueError("PDF text limit exceeded")
        if not text.strip() and (page.get_contents() is not None or "/Annots" in page):
            raise ValueError("Unreadable PDF page. Import via OCR.")
        blocks.append(TextBlock(text, page=number, locator=f"page:{number}"))
    return ExtractedDocument(tuple(blocks), pages)


def _text(raw: bytes) -> ExtractedDocument:
    """Decode a UTF-8 upload into one parser-neutral source block."""
    return ExtractedDocument((TextBlock(raw.decode("utf-8-sig")),))


class ParserRegistry:
    """Select an extractor by registered format without changing the chunk strategy."""

    def __init__(self) -> None:
        """Create independent parser and process-isolation capability registries."""
        self.isolated: set[str] = set()
        self.parsers: dict[str, Callable[[bytes], ExtractedDocument]] = {}

    def register(
        self, suffix: str, parser: Callable[[bytes], ExtractedDocument], *, isolated: bool = False
    ) -> None:
        """Register a format explicitly for this ingestion channel."""
        self.parsers[suffix.casefold()] = parser
        if isolated:
            self.isolated.add(suffix.casefold())

    def needs_process(self, filename: str) -> bool:
        """Expose a capability without coupling execution to a file extension."""
        return PurePosixPath(filename).suffix.casefold() in self.isolated

    def extract(self, filename: str, raw: bytes) -> ExtractedDocument:
        """Extract reusable source units before producing search chunks."""
        return self.parsers[PurePosixPath(filename).suffix.casefold()](raw)


def chunk_content(content: ExtractedDocument) -> tuple[list[IndexedChunk], int | None]:
    """Apply the current text splitter to parser-neutral source units."""
    chunks = []
    for block in content.blocks:
        for chunk in text_chunks(block.text, page=block.page):
            if block.locator:
                chunk.locator = f"{block.locator} {chunk.locator or ''}".strip()
            if block.section and chunk.section is None:
                chunk.section = block.section
            chunks.append(chunk)
    if not chunks:
        raise ValueError("No searchable text")
    return chunks, content.pages


PARSERS = ParserRegistry()
for suffix, parser in ((".pdf", _pdf), (".md", _text), (".txt", _text)):
    PARSERS.register(suffix, parser, isolated=suffix == ".pdf")


def parse_upload(filename: str, raw: bytes) -> tuple[list[IndexedChunk], int | None]:
    """Run extraction and chunking through separate replaceable boundaries."""
    return chunk_content(PARSERS.extract(filename, raw))
