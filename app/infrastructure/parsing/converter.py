"""Convert local documents with Docling and retain source provenance."""

import hashlib
import json
import os
import time
from dataclasses import asdict, dataclass
from importlib.metadata import version
from pathlib import Path

from app.infrastructure.parsing.inventory import file_hash, inspect_source, write_json

PARSER_REVISION = 2
ARTIFACTS = ("document.md", "document.docling.json", "blocks.json")


@dataclass(frozen=True)
class ConversionOptions:
    """Serializable settings that also determine cache identity."""

    ocr: str = "rapidocr"
    force_ocr: bool = False
    page_start: int = 1
    page_end: int = 2_147_483_647
    artifacts_path: str | None = None


def dependency_versions() -> dict[str, str]:
    """Record relevant parser and OCR library versions."""
    return {
        name: version(name)
        for name in ("docling", "docling-core", "rapidocr", "onnxruntime", "docling-ibm-models")
    }


def make_converter(options: ConversionOptions):
    """Build a reusable converter with explicit Cyrillic OCR and PDF tables."""
    from docling.datamodel.base_models import InputFormat
    from docling.datamodel.pipeline_options import (
        OcrMode,
        PdfPipelineOptions,
        RapidOcrOptions,
        TableFormerMode,
        TableStructureOptions,
        TesseractCliOcrOptions,
    )
    from docling.document_converter import DocumentConverter, PdfFormatOption

    if options.force_ocr and options.ocr == "none":
        raise ValueError("--force-ocr requires an OCR engine")
    pipeline = PdfPipelineOptions(
        do_ocr=options.ocr != "none", do_table_structure=True, generate_parsed_pages=True
    )
    pipeline.table_structure_options = TableStructureOptions(mode=TableFormerMode.ACCURATE)
    mode = OcrMode.FULL_PAGE if options.force_ocr else OcrMode.DEFAULT
    if options.ocr == "rapidocr":
        rapidocr_params = {}
        if cache_dir := os.environ.get("RAPIDOCR_MODEL_DIR"):
            rapidocr_params["Global.model_root_dir"] = str(Path(cache_dir).resolve())
        pipeline.ocr_options = RapidOcrOptions(
            lang=["cyrillic"], mode=mode, rapidocr_params=rapidocr_params
        )
    elif options.ocr == "tesseract":
        pipeline.ocr_options = TesseractCliOcrOptions(lang=["rus", "eng"], mode=mode)
    if options.artifacts_path:
        pipeline.artifacts_path = Path(options.artifacts_path)
    return DocumentConverter(
        allowed_formats=[InputFormat.PDF, InputFormat.DOCX, InputFormat.XLSX],
        format_options={InputFormat.PDF: PdfFormatOption(pipeline_options=pipeline)},
    )


def document_blocks(document, source_format: str) -> list[dict]:
    """Extract structural units with real PDF pages and worksheet sections."""
    from docling_core.types.doc import (
        ContentLayer,
        GroupItem,
        SectionHeaderItem,
        TableItem,
        TextItem,
    )

    headings: dict[int, str] = {}
    blocks = []
    table_level = None
    layers = (
        set(ContentLayer)
        if source_format == "xlsx"
        else {ContentLayer.BODY, ContentLayer.FURNITURE}
    )
    for item, depth in document.iterate_items(
        traverse_pictures=True, included_content_layers=layers
    ):
        if table_level is not None:
            if depth > table_level:
                continue
            table_level = None
        if isinstance(item, SectionHeaderItem):
            headings = {level: title for level, title in headings.items() if level < item.level}
            headings[item.level] = item.text
        section = " / ".join(headings.values()) or None
        if source_format == "xlsx":
            ancestor = item
            while ancestor.parent:
                ancestor = ancestor.parent.resolve(document)
                if isinstance(ancestor, GroupItem) and ancestor.label.value == "sheet":
                    section = ancestor.name
                    break
        if isinstance(item, TableItem):
            text = item.export_to_markdown(doc=document)
            kind = "table"
            table_level = depth
        elif isinstance(item, TextItem):
            text = item.text
            kind = item.label.value
        else:
            continue
        if not text.strip():
            continue
        pages = sorted({p.page_no for p in item.prov}) if source_format == "pdf" else []
        blocks.append(
            {
                "text": text.strip(),
                "page": pages[0] if pages else None,
                "source_pages": pages,
                "section": section,
                "kind": kind,
                "ref": item.self_ref,
            }
        )
    return blocks


class CorpusConverter:
    """Reuse model instances and maintain verifiable per-document caches."""

    def __init__(self, output: Path, options: ConversionOptions) -> None:
        """Configure output without downloading or initializing any models."""
        self.output = output
        self.options = options
        self.versions = dependency_versions()
        self._converter = None

    def convert(
        self,
        path: Path,
        root: Path,
        *,
        force: bool = False,
        verified_blank_pages: tuple[int, ...] = (),
    ) -> dict:
        """Convert one file; only complete, unmodified artifacts qualify as cached."""
        started = time.monotonic()
        record = inspect_source(path, root)
        if any(page < 1 or page > record.get("pages", 0) for page in verified_blank_pages):
            raise ValueError("Verified blank pages must be real PDF page numbers")
        destination = self.output / record["id"]
        metadata_path = destination / "metadata.json"
        fingerprint = {
            "sha256": record["sha256"],
            "source_path": record["source_path"],
            "options": asdict(self.options),
            "versions": self.versions,
            "parser_revision": PARSER_REVISION,
            "verified_blank_pages": sorted(verified_blank_pages),
        }
        key = hashlib.sha256(json.dumps(fingerprint, sort_keys=True).encode()).hexdigest()
        if not force and metadata_path.exists():
            try:
                cached = json.loads(metadata_path.read_text(encoding="utf-8"))
                valid = (
                    cached["cache_key"] == key
                    and cached["status"] == "success"
                    and cached["complete"]
                    and all(
                        file_hash(destination / name) == cached["artifact_hashes"][name]
                        for name in ARTIFACTS
                    )
                )
                if valid:
                    return {**cached, "cached": True, "elapsed_seconds": time.monotonic() - started}
            except (OSError, ValueError, KeyError, TypeError):
                pass
        # Invalidate the old success marker before attempting a replacement conversion.
        write_json(metadata_path, {**record, "status": "started", "cache_key": key})
        try:
            if self._converter is None:
                self._converter = make_converter(self.options)
            result = self._converter.convert(
                path,
                raises_on_error=False,
                page_range=(self.options.page_start, self.options.page_end),
            )
            if result.status.value not in {"success", "partial_success"}:
                raise ValueError(f"Docling: {result.status.value}; {result.errors}")
            document = result.document
            from docling_core.types.doc import ContentLayer

            layers = (
                set(ContentLayer)
                if record["format"] == "xlsx"
                else {ContentLayer.BODY, ContentLayer.FURNITURE}
            )
            markdown = document.export_to_markdown(
                traverse_pictures=True, included_content_layers=layers
            )
            blocks = document_blocks(document, record["format"])
            warnings = [str(error) for error in result.errors]
            complete = result.status.value == "success"
            if record["format"] == "pdf":
                expected = set(range(1, record["pages"] + 1))
                populated = {page for b in blocks for page in b["source_pages"]}
                missing = sorted(expected - populated - set(verified_blank_pages))
                if missing:
                    warnings.append(f"PDF pages without extracted content: {missing}")
                    complete = False
                if verified_blank_pages:
                    warnings.append(
                        f"Manually verified blank pages: {sorted(verified_blank_pages)}"
                    )
            if not blocks or not markdown.strip():
                raise ValueError("Empty conversion result")
            if any(len(block["source_pages"]) > 1 for block in blocks):
                warnings.append("Multi-page blocks use their first page in the backend index")
            if record["format"] == "xlsx":
                expected_sheets = {s["name"] for s in record["sheets"] if s["nonempty_cells"]}
                missing_sheets = expected_sheets - {b["section"] for b in blocks}
                if missing_sheets:
                    complete = False
                    warnings.append(f"Missing worksheets: {sorted(missing_sheets)}")
                if any(s["formulas_without_cache"] for s in record["sheets"]):
                    warnings.append(
                        "Some formulas have no saved result; no recalculation performed"
                    )
            (destination / "document.md").write_text(markdown, encoding="utf-8")
            document.save_as_json(destination / "document.docling.json")
            write_json(destination / "blocks.json", blocks)
            ocr_used = any(cell.from_ocr for page in result.pages for cell in page.cells)
            metadata = {
                **record,
                "status": "success" if complete else "partial_success",
                "complete": complete,
                "cache_key": key,
                "configuration": fingerprint,
                "ocr_used": ocr_used,
                "verified_blank_pages": sorted(verified_blank_pages),
                "warnings": warnings,
                "blocks": len(blocks),
                "tables": len(document.tables),
                "markdown_chars": len(markdown),
                "elapsed_seconds": round(time.monotonic() - started, 3),
                "artifact_hashes": {name: file_hash(destination / name) for name in ARTIFACTS},
            }
            write_json(metadata_path, metadata)
            return {**metadata, "cached": False}
        except Exception as exc:
            write_json(metadata_path, {**record, "status": "error", "error": str(exc)})
            raise
