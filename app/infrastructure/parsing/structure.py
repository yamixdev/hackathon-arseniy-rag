"""Recover section ancestry from declared headings and native PDF typography."""

import json
import re
from pathlib import Path

from pypdf import PdfReader

from app.domain.evidence import VERSION


def contextual_blocks(blocks: list[dict], levels: dict[str, int] | None = None) -> list[dict]:
    """Keep headings and their version-bearing ancestors without inventing missing text."""
    headings: list[tuple[int, str, str | None]] = []
    result = []
    for original in blocks:
        block = dict(original)
        reference = (block.get("ref") or "").split(" ", 1)[0] or None
        level = (levels or {}).get(block.get("ref"), block.get("level"))
        if block["kind"] == "section_header" and level is not None:
            headings = [heading for heading in headings if heading[0] < level]
            headings.append((level, block["text"], reference))
        if headings:
            block["section"] = " / ".join(title for _, title, _ in headings)
            parents = [
                ref
                for _, title, ref in headings
                if ref and ref != reference and VERSION.search(title)
            ]
            if block["kind"] != "table":
                parents.extend(ref for _, _, ref in headings[-2:] if ref and ref != reference)
            block["context_refs"] = list(dict.fromkeys([*block.get("context_refs", []), *parents]))
        result.append(block)
    return result


def _plain(text: str) -> str:
    """Compare native spans and extracted heading labels without layout whitespace."""
    return "".join(re.findall(r"\w+", text.casefold()))


def _reference(block: dict) -> str:
    """Read the stable block reference before appended PDF region coordinates."""
    return (block.get("ref") or "").split(" ", 1)[0]


def _native_spans(reader: PdfReader, page: int) -> list[tuple[str, float]]:
    """Read normalized native PDF spans and font sizes for heading hierarchy recovery."""
    spans: list[tuple[str, float]] = []

    def visitor(text: str, cm: list, tm: list, font: dict | None, size: float) -> None:
        """Collect native text with font size while ignoring tiny non-heading fragments."""
        normalized = _plain(text)
        if len(normalized) >= 4:
            spans.append((normalized, round(size, 1)))

    reader.pages[page - 1].extract_text(visitor_text=visitor)
    return spans


def pdf_heading_levels(blocks: list[dict], source: Path, document_path: Path) -> dict[str, int]:
    """Use native font sizes when flat parser headings hide real PDF nesting."""
    document = json.loads(document_path.read_text(encoding="utf-8"))
    declared = {item["self_ref"]: item.get("level", 1) for item in document.get("texts", [])}
    headers = [block for block in blocks if block["kind"] == "section_header"]
    if len(set(declared.values())) > 1:
        return {
            block["ref"]: declared.get(_reference(block), block.get("level") or 1)
            for block in headers
        }
    sizes: dict[str, float] = {}
    reader = PdfReader(source)
    for page in {block["page"] for block in headers if block.get("page")}:
        spans = _native_spans(reader, page)
        for header in (block for block in headers if block["page"] == page):
            label = _plain(header["text"])
            matches = [(len(text), size) for text, size in spans if text in label]
            if matches:
                sizes[header["ref"]] = max(matches)[1]
    ordered = sorted(set(sizes.values()), reverse=True)
    flat = len(set(declared.values())) <= 1
    fallback = len(ordered) + 1 if sizes and flat else 1
    result = {
        block["ref"]: (
            fallback if sizes else declared.get(_reference(block), block.get("level") or 1)
        )
        for block in headers
    }
    result.update({ref: ordered.index(size) + 1 for ref, size in sizes.items()})
    for block in headers:
        if re.match(r"^(?:приложение|appendix)\s+\w+", block["text"], re.IGNORECASE):
            result[block["ref"]] = 0
    return result


def _extent(table: dict, document: dict) -> tuple[float, float]:
    """Express table top and bottom as page-height fractions in bottom-left coordinates."""
    region = table["prov"][0]
    height = document["pages"][str(region["page_no"])]["size"]["height"]
    box = region["bbox"]
    if box["coord_origin"] == "TOPLEFT":
        return 1 - box["t"] / height, 1 - box["b"] / height
    return box["t"] / height, box["b"] / height


def _aligned_tables(left: dict, right: dict) -> bool:
    """Require matching column count and near-identical horizontal table edges."""
    if left["data"]["num_cols"] != right["data"]["num_cols"]:
        return False
    a, b = left["prov"][0]["bbox"], right["prov"][0]["bbox"]
    width = max(a["r"] - a["l"], b["r"] - b["l"])
    tolerance = max(3, width * 0.02)
    return width > 0 and max(abs(a["l"] - b["l"]), abs(a["r"] - b["r"])) <= tolerance


def _has_column_header(table: dict) -> bool:
    """Reject explicit new headers; a partially mislabelled row is not a full header."""
    first = [
        cell
        for cell in table["data"].get("table_cells", [])
        if cell.get("start_row_offset_idx", 0) == 0
    ]
    return bool(first) and all(cell.get("column_header", False) for cell in first)


def _continues(previous: dict, current: dict, tables: dict, document: dict) -> bool:
    """Link only adjacent aligned tables without a fresh header in the same section."""
    if current["page"] != previous["page"] + 1 or current["section"] != previous["section"]:
        return False
    left, right = tables[_reference(previous)], tables[_reference(current)]
    if not _aligned_tables(left, right) or _has_column_header(right):
        return False
    top, _ = _extent(right, document)
    _, bottom = _extent(left, document)
    cells = current["text"].splitlines()[0].split("|")
    return (
        top >= 0.75
        and bottom <= 0.25
        and any(re.fullmatch(r"\d+(?:[.,]\d+)?", cell.strip()) for cell in cells)
    )


def pdf_table_context(blocks: list[dict], document_path: Path) -> list[dict]:
    """Link adjacent-page continuations to the original header's own source block."""
    document = json.loads(document_path.read_text(encoding="utf-8"))
    tables = {f"#/tables/{i}": table for i, table in enumerate(document.get("tables", []))}
    previous = None
    origin = None
    result = []
    for original in blocks:
        block = dict(original)
        if block["kind"] == "caption":
            previous = None
        if block["kind"] == "table" and _reference(block) in tables:
            if previous is not None and _continues(previous, block, tables, document):
                block["context_refs"] = [*block.get("context_refs", []), origin]
            else:
                origin = _reference(block)
            previous = block
        result.append(block)
    return result
