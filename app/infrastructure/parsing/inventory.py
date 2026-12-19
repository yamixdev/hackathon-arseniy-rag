"""Inspect source files without invoking OCR or downloading models."""

import hashlib
import json
from pathlib import Path

from app.domain.access import COMPANY_IDS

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


def artifact_id(relative: str) -> str:
    """Conversion artifacts use the source path, independent of reviewed logical IDs."""
    return "kb-" + hashlib.sha256(relative.encode("utf-8")).hexdigest()[:20]


def source_record(path: Path, root: Path) -> dict:
    """Build stable path-based identity and leave visibility explicitly unassigned."""
    relative = path.relative_to(root).as_posix()
    return {
        "id": artifact_id(relative),
        "source_path": relative,
        "title": path.stem,
        "doc_type": "other",
        "visibility": [],
        "sha256": file_hash(path),
        "size_bytes": path.stat().st_size,
        "format": path.suffix.lower()[1:],
    }


def build_manifest(
    source: Path, previous: dict | None = None, default_visibility: list[str] | None = None
) -> dict:
    """Refresh inventory while preserving reviewed metadata and unchanged blank pages."""
    root = source if source.is_dir() else source.parent
    old_records = {item["source_path"]: item for item in (previous or {}).get("documents", [])}
    records = []
    errors = []
    for path in discover(source):
        try:
            record = inspect_source(path, root)
            old = old_records.get(record["source_path"], {})
            record = review_record(record, old, default_visibility)
            records.append(record)
        except Exception as exc:  # noqa: BLE001 - inspect every file in a batch
            relative = path.relative_to(root).as_posix()
            if relative in old_records:
                records.append(old_records[relative])
            errors.append({"source_path": relative, "error": str(exc)})
    return {"documents": records, "errors": errors}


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

        document = Document(str(path))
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


def review_record(record: dict, old: dict, default_visibility: list[str] | None) -> dict:
    """Apply reviewed metadata while tracking values inherited from defaults."""
    for field in (
        "id",
        "owner",
        "valid_from",
        "valid_to",
        "title",
        "doc_type",
        "visibility",
        "doc_date",
        "counterparty",
    ):
        if field in old:
            record[field] = old[field]
    if old.get("sha256") == record["sha256"] and "verified_blank_pages" in old:
        record["verified_blank_pages"] = old["verified_blank_pages"]
    if old.get("default_visibility") == old.get("visibility"):
        if default_visibility is not None:
            record["visibility"] = []
        elif "default_visibility" in old:
            record["default_visibility"] = old["default_visibility"]
    if not record["visibility"] and default_visibility:
        folder, separator, _ = record["source_path"].partition("/")
        if separator and folder.casefold() in COMPANY_IDS | {"shared"}:
            record["visibility"] = [folder.casefold()]
        else:
            record["visibility"] = list(default_visibility)
        record["default_visibility"] = list(record["visibility"])
    return record
