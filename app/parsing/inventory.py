"""Inspect source files without invoking OCR or downloading models."""

import hashlib
import json
from pathlib import Path

SUPPORTED = {".pdf", ".docx", ".xlsx"}


def write_json(path: Path, value: object) -> None:
    """Write UTF-8 JSON, replacing the destination only after serialization."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.replace(path)


def file_hash(path: Path) -> str:
    """Hash file bytes in bounded memory."""
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def discover(source: Path) -> list[Path]:
    """List supported files in a stable order, ignoring Office lock files."""
    if not source.exists():
        raise FileNotFoundError(source)
    files = [source] if source.is_file() else source.rglob("*")
    return sorted(
        (
            p
            for p in files
            if p.is_file() and p.suffix.lower() in SUPPORTED and not p.name.startswith("~$")
        ),
        key=lambda p: p.as_posix().casefold(),
    )


def source_record(path: Path, root: Path) -> dict:
    """Build stable path-based identity and leave visibility explicitly unassigned."""
    relative = path.relative_to(root).as_posix()
    return {
        "id": "kb-" + hashlib.sha256(relative.encode("utf-8")).hexdigest()[:20],
        "source_path": relative,
        "title": path.stem,
        "doc_type": "other",
        "visibility": [],
        "sha256": file_hash(path),
        "size_bytes": path.stat().st_size,
        "format": path.suffix.lower()[1:],
    }


def inspect_source(path: Path, root: Path) -> dict:
    """Inspect pages, paragraphs, sheets and formula caches using native readers."""
    record = source_record(path, root)
    if path.suffix.lower() == ".pdf":
        from pypdf import PdfReader

        reader = PdfReader(path)
        counts = [len((page.extract_text() or "").strip()) for page in reader.pages]
        record.update(pages=len(counts), text_chars_by_page=counts)
    elif path.suffix.lower() == ".docx":
        from docx import Document

        document = Document(path)
        record.update(
            paragraphs=len(document.paragraphs),
            tables=len(document.tables),
            paragraph_chars=sum(len(p.text) for p in document.paragraphs),
        )
    else:
        from openpyxl import load_workbook

        workbook = load_workbook(path, data_only=False)
        cached = load_workbook(path, data_only=True)
        try:
            sheets = []
            for sheet in workbook:
                cells = [c for row in sheet for c in row if c.value is not None]
                formulas = [c for c in cells if c.data_type == "f"]
                sheets.append(
                    {
                        "name": sheet.title,
                        "state": sheet.sheet_state,
                        "nonempty_cells": len(cells),
                        "rows": sheet.max_row,
                        "columns": sheet.max_column,
                        "merged_ranges": [str(r) for r in sheet.merged_cells.ranges],
                        "formulas": len(formulas),
                        "formulas_without_cache": sum(
                            cached[sheet.title][c.coordinate].value is None for c in formulas
                        ),
                    }
                )
            record["sheets"] = sheets
        finally:
            workbook.close()
            cached.close()
    return record
