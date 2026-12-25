"""Build the existing backend index from reviewed conversion artifacts."""

import json
import re
from pathlib import Path

from app.infrastructure.index_models import IndexedChunk, IndexedDocument
from app.infrastructure.parsing.converter import ARTIFACTS
from app.infrastructure.parsing.inventory import artifact_id, file_hash
from app.infrastructure.parsing.structure import (
    contextual_blocks,
    pdf_heading_levels,
    pdf_table_context,
)


def split_text(text: str, size: int, overlap: int) -> list[str]:
    """Split long text near word boundaries with bounded character overlap."""
    if not 100 <= size <= 25_000 or not 0 <= overlap < size // 2:
        raise ValueError("Require 100 <= size <= 25000 and 0 <= overlap < size / 2")
    text = text.strip()
    parts = []
    start = 0
    while start < len(text):
        end = min(start + size, len(text))
        if end < len(text):
            boundary = text.rfind(" ", start + size // 2, end)
            if boundary > start:
                end = boundary
        part = text[start:end].strip()
        if part:
            parts.append(part)
        if end == len(text):
            break
        start = max(start + 1, end - overlap)
    return parts


def _compact_table_lines(text: str) -> list[str]:
    """Remove layout padding while preserving data cells containing literal dashes."""
    # Docling pads Markdown cells for display; padding must not consume the chunk budget.
    lines = []
    for line in text.splitlines():
        if not line.strip():
            continue
        cells = [cell.strip() for cell in re.split(r"(?<!\\)\|", line)]
        if all(re.fullmatch(r":?-+:?", cell) for cell in cells if cell):
            cells = [re.sub(r"-{3,}", "---", cell) for cell in cells]
        lines.append(" | ".join(cells).strip())
    return lines


def split_table(text: str, size: int) -> list[str]:
    """Split Markdown tables between rows, repeating their column headers."""
    lines = _compact_table_lines(text)
    if len(lines) < 3:
        if len(text) > 25_000:
            raise ValueError("Table exceeds the backend limit and has no separable rows")
        return [text]
    header = lines[:2]
    if len("\n".join(header)) >= 25_000:
        raise ValueError("Table header exceeds the backend limit")
    parts = []
    current = list(header)
    for row in lines[2:]:
        if len("\n".join([*header, row])) > 25_000:
            raise ValueError("One table row exceeds the backend limit; manual review required")
        if len(current) > 2 and len("\n".join([*current, row])) > size:
            parts.append("\n".join(current))
            current = list(header)
        current.append(row)
    if len(current) > 2:
        parts.append("\n".join(current))
    return parts


def chunks_from_blocks(
    blocks: list[dict],
    size: int = 1800,
    overlap: int = 200,
    *,
    heading_levels: dict[str, int] | None = None,
) -> list[IndexedChunk]:
    """Group text by page and section, preserving tables as row-based fragments."""
    split_text("", size, overlap)
    chunks = []
    pending = []
    refs: list[tuple[int, int, str]] = []
    contexts: set[str] = set()
    location = (None, None)

    def flush() -> None:
        """Emit accumulated text without crossing source boundaries."""
        joined = "\n\n".join(pending)
        cursor = 0
        for text in split_text(joined, size, overlap):
            start = joined.index(text, cursor)
            end = start + len(text)
            cursor = max(start + 1, end - overlap)
            locations = [ref for left, right, ref in refs if left < end and start < right]
            chunks.append(
                IndexedChunk(
                    text=text,
                    page=location[0],
                    section=location[1],
                    locator=",".join(locations) or None,
                    context_refs=sorted(contexts),
                )
            )
        pending.clear()
        refs.clear()
        contexts.clear()

    for block in contextual_blocks(blocks, heading_levels):
        key = (block["page"], block["section"])
        if key != location or block["kind"] == "table":
            flush()
            location = key
        if block["kind"] == "table":
            chunks.extend(
                IndexedChunk(
                    text=text,
                    page=key[0],
                    section=key[1],
                    locator=block.get("ref"),
                    context_refs=block.get("context_refs", []),
                )
                for text in split_table(block["text"], size)
            )
        else:
            contexts.update(block.get("context_refs", []))
            if block.get("ref"):
                start = sum(len(text) for text in pending) + 2 * len(pending)
                refs.append((start, start + len(block["text"]), block["ref"]))
            pending.append(block["text"])
    flush()
    return chunks


def _locations(blocks: list[dict], directory: Path, metadata: dict) -> None:
    """Enrich block references with PDF regions or the containing worksheet extent."""
    if metadata.get("format") == "xlsx":
        from openpyxl.utils.cell import get_column_letter

        extents = {
            s["name"]: f"A1:{get_column_letter(s['columns'])}{s['rows']}"
            for s in metadata.get("sheets", [])
        }
        for block in blocks:
            if block["section"] in extents:
                block["ref"] = f"{block.get('ref', '')} worksheet:{extents[block['section']]}"
    elif metadata.get("format") == "pdf":
        document = json.loads((directory / "document.docling.json").read_text(encoding="utf-8"))
        for block in blocks:
            ref = block.get("ref", "").split("/")
            if len(ref) != 3 or not ref[2].isdigit():
                continue
            items = document.get(ref[1], [])
            if int(ref[2]) >= len(items):
                continue
            for region in items[int(ref[2])].get("prov", []):
                box = region.get("bbox")
                if box:
                    coords = ",".join(str(round(box[k], 2)) for k in ("l", "t", "r", "b"))
                    block["ref"] += f" p{region['page_no']}:{box['coord_origin']}({coords})"


def export_documents(
    manifest: dict, converted: Path, source_root: Path, size: int = 1800, overlap: int = 200
) -> list[IndexedDocument]:
    """Validate complete results and explicit visibility before creating an index."""
    if manifest.get("errors"):
        raise ValueError("Manifest contains inspection errors")
    documents = []
    for entry in manifest["documents"]:
        documents.append(export_document(entry, converted, source_root, size, overlap))
    if not documents or len({d.id for d in documents}) != len(documents):
        raise ValueError("Index must contain documents with unique IDs")
    return documents


def spreadsheet_blocks(source: Path) -> list[dict]:
    """Expose each data row with its exact cells and the repeated header range."""
    from openpyxl import load_workbook
    from openpyxl.utils.cell import get_column_letter

    book = load_workbook(source, read_only=True, data_only=True)
    blocks = []
    try:
        for sheet in book:
            rows = [
                (n, list(row))
                for n, row in enumerate(sheet.iter_rows(values_only=True), 1)
                if any(v is not None for v in row)
            ]
            if not rows:
                continue
            header_no, header = rows[0]
            width = max(len(row) for _, row in rows)
            last = get_column_letter(width)

            def line(values: list) -> str:
                """Render spreadsheet values as Markdown cells while escaping literal separators."""
                return (
                    "| "
                    + " | ".join("" if v is None else str(v).replace("|", "\\|") for v in values)
                    + " |"
                )

            for row_no, values in rows[1:] or rows:
                prefix = f"{sheet.title}!A{header_no}:{last}{header_no}"
                coordinates = f"{sheet.title}!A{row_no}:{last}{row_no}"
                blocks.append(
                    {
                        "text": line(header) + "\n" + line(["---"] * width) + "\n" + line(values),
                        "page": None,
                        "section": sheet.title,
                        "kind": "table",
                        "ref": f"worksheet:{prefix},{coordinates}",
                    }
                )
    finally:
        book.close()
    return blocks


def export_document(
    entry: dict, converted: Path, source_root: Path, size: int, overlap: int
) -> IndexedDocument:
    """Verify one prepared source and map it into the canonical index contract."""
    if not entry.get("visibility"):
        raise ValueError(f"Visibility is not reviewed: {entry['source_path']}")
    identity = entry["id"]
    # IDs are artifact directory names; reject paths supplied through edited manifests.
    if Path(identity).name != identity or identity in {".", ".."}:
        raise ValueError(f"Invalid document ID: {identity}")
    directory = converted / artifact_id(entry["source_path"])
    if not directory.exists():
        directory = converted / identity
    metadata = json.loads((directory / "metadata.json").read_text(encoding="utf-8"))
    source = (source_root / entry["source_path"]).resolve()
    if not source.is_relative_to(source_root.resolve()):
        raise ValueError("Source path escapes the corpus directory")
    if (
        metadata["status"] != "success"
        or not metadata["complete"]
        or metadata["source_path"] != entry["source_path"]
        or metadata["sha256"] != entry["sha256"]
        or file_hash(source) != entry["sha256"]
    ):
        raise ValueError(f"Incomplete or stale conversion: {identity}")
    for artifact in ARTIFACTS:
        if file_hash(directory / artifact) != metadata["artifact_hashes"][artifact]:
            raise ValueError(f"Modified conversion artifact: {identity}/{artifact}")
    blocks = json.loads((directory / "blocks.json").read_text(encoding="utf-8"))
    if entry["format"] == "xlsx":
        blocks = spreadsheet_blocks(source)
    else:
        _locations(blocks, directory, metadata)
    heading_levels = (
        pdf_heading_levels(blocks, source, directory / "document.docling.json")
        if entry["format"] == "pdf"
        else None
    )
    if entry["format"] == "pdf":
        blocks = pdf_table_context(
            contextual_blocks(blocks, heading_levels), directory / "document.docling.json"
        )
    return IndexedDocument(
        id=identity,
        owner=entry.get("owner"),
        valid_from=entry.get("valid_from"),
        valid_to=entry.get("valid_to"),
        content_hash=entry["sha256"],
        title=entry["title"],
        source_path=entry["source_path"],
        doc_type=entry["doc_type"],
        visibility=entry["visibility"],
        pages=metadata.get("pages") if entry["format"] == "pdf" else None,
        ocr_used=metadata["ocr_used"],
        doc_date=entry.get("doc_date"),
        counterparty=entry.get("counterparty"),
        chunks=chunks_from_blocks(blocks, size, overlap, heading_levels=heading_levels),
    )
