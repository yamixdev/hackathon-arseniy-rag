"""Regression checks for provenance, table splitting and index admission."""

import json

import pytest

from app.infrastructure.parsing.index_export import (
    chunks_from_blocks,
    export_documents,
    split_table,
    split_text,
)
from app.infrastructure.parsing.inventory import file_hash, source_record, write_json


def test_text_chunks_cover_content_and_keep_overlap():
    """Every word survives splitting and adjacent chunks share context."""
    text = " ".join(f"word{i:04}" for i in range(300))
    chunks = split_text(text, 300, 60)
    for word in text.split():
        assert any(word in chunk.split() for chunk in chunks)
    assert all(len(chunk) <= 300 for chunk in chunks)
    assert set(chunks[0].split()) & set(chunks[1].split())


def test_page_boundaries_and_table_headers_survive_chunking():
    """No chunk crosses pages and every table fragment has its column names."""
    table = "| Command | Meaning |\n| --- | --- |\n" + "\n".join(
        f"| CMD{i} | Description of command {i} |" for i in range(30)
    )
    blocks = [
        {"text": "First page", "page": 1, "section": "Setup", "kind": "text"},
        {"text": "Second page", "page": 2, "section": "Setup", "kind": "text"},
        {"text": table, "page": 2, "section": "Commands", "kind": "table"},
    ]
    chunks = chunks_from_blocks(blocks, 300, 30)
    assert chunks[0].page == 1 and chunks[0].text == "First page"
    assert chunks[1].page == 2 and chunks[1].text == "Second page"
    tables = chunks[2:]
    assert len(tables) > 1
    assert all(c.text.startswith("| Command | Meaning |\n| --- | --- |") for c in tables)
    assert all(c.page == 2 and c.section == "Commands" for c in tables)
    for index in range(30):
        assert sum(f"| CMD{index} |" in c.text for c in tables) == 1


def test_oversized_table_row_requires_review():
    """Never silently truncate a row that exceeds the backend schema."""
    with pytest.raises(ValueError, match="row exceeds"):
        split_table("| A |\n| --- |\n| " + "a" * 25_001 + " |", 1800)


@pytest.fixture
def prepared_corpus(tmp_path):
    """Prepare artifacts without importing heavy parsing dependencies."""
    source = tmp_path / "source"
    source.mkdir()
    original = source / "example.docx"
    original.write_bytes(b"source document")
    entry = source_record(original, source)
    entry["visibility"] = ["mielta"]
    converted = tmp_path / "converted"
    directory = converted / entry["id"]
    directory.mkdir(parents=True)
    (directory / "document.md").write_text("Useful content", encoding="utf-8")
    write_json(directory / "document.docling.json", {})
    write_json(
        directory / "blocks.json",
        [
            {"text": "Useful content", "page": None, "section": "Setup", "kind": "text"},
        ],
    )
    write_json(
        directory / "metadata.json",
        {
            **entry,
            "status": "success",
            "complete": True,
            "ocr_used": False,
            "artifact_hashes": {
                name: file_hash(directory / name)
                for name in ("document.md", "document.docling.json", "blocks.json")
            },
        },
    )
    return {"documents": [entry]}, converted, source, directory


def test_export_preserves_visibility_and_omits_office_page_numbers(prepared_corpus):
    """Use the real backend schema rather than a second index format."""
    manifest, converted, source, _ = prepared_corpus
    document = export_documents(manifest, converted, source)[0]
    assert document.visibility == ["mielta"]
    assert document.pages is None and document.chunks[0].page is None
    assert document.chunks[0].section == "Setup"


@pytest.mark.parametrize("problem", ["visibility", "source", "artifact", "partial"])
def test_export_rejects_unreviewed_stale_or_partial_results(prepared_corpus, problem):
    """Prevent accidental publication and reuse of outdated extracted content."""
    manifest, converted, source, directory = prepared_corpus
    if problem == "visibility":
        manifest["documents"][0]["visibility"] = []
    elif problem == "source":
        (source / "example.docx").write_bytes(b"changed")
    elif problem == "artifact":
        (directory / "blocks.json").write_text("[]", encoding="utf-8")
    else:
        path = directory / "metadata.json"
        metadata = json.loads(path.read_text(encoding="utf-8"))
        metadata["complete"] = False
        write_json(path, metadata)
    with pytest.raises(ValueError):
        export_documents(manifest, converted, source)


def test_real_office_conversion_preserves_lists_sheets_and_table_values(tmp_path):
    """Exercise real Docling on small Office fixtures without downloading PDF models."""
    pytest.importorskip("docling")
    from docx import Document
    from openpyxl import Workbook

    from app.infrastructure.parsing.converter import ConversionOptions, CorpusConverter

    source = tmp_path / "source"
    source.mkdir()
    word = Document()
    word.add_heading("Настройка", level=1)
    word.add_paragraph("Проверить питание", style="List Bullet")
    word.save(source / "guide.docx")
    book = Workbook()
    book.active.title = "Команды"
    book.active.append(["Команда", "Описание"])
    book.active.append(["STATUS", "Проверка питания"])
    second = book.create_sheet("Другой лист")
    second.append(["Режим", "Значение"])
    second.append(["Interval", 120])
    book.save(source / "commands.xlsx")
    converter = CorpusConverter(tmp_path / "output", ConversionOptions(ocr="none"))
    for name in ("guide.docx", "commands.xlsx"):
        result = converter.convert(source / name, source)
        assert result["status"] == "success"
        destination = converter.output / result["id"]
        blocks = json.loads((destination / "blocks.json").read_text(encoding="utf-8"))
        assert all(block["page"] is None for block in blocks)
        markdown = (destination / "document.md").read_text(encoding="utf-8")
        if name.endswith("xlsx"):
            assert {b["section"] for b in blocks} == {"Команды", "Другой лист"}
            assert "STATUS" in markdown and "120" in markdown
        else:
            assert "Настройка" in markdown and "Проверить питание" in markdown
        assert converter.convert(source / name, source)["cached"]
        (destination / "document.md").write_text("tampered", encoding="utf-8")
        assert not converter.convert(source / name, source)["cached"]
        write_json(destination / "metadata.json", [])
        assert not converter.convert(source / name, source)["cached"]


def test_pdf_furniture_is_preserved_with_original_page():
    """Keep contract identifiers even when classified as a page header."""
    core = pytest.importorskip("docling_core.types.doc")
    from app.infrastructure.parsing.converter import document_blocks

    doc = core.DoclingDocument(name="contract")
    doc.add_page(page_no=3, size=core.Size(width=600, height=800))
    doc.add_text(
        label=core.DocItemLabel.PAGE_HEADER,
        text="Договор №127313ПО",
        content_layer=core.ContentLayer.FURNITURE,
        prov=core.ProvenanceItem(
            page_no=3,
            bbox=core.BoundingBox(l=10, t=30, r=300, b=10),
            charspan=(0, 17),
        ),
    )
    blocks = document_blocks(doc, "pdf")
    assert len(blocks) == 1
    assert blocks[0]["text"] == "Договор №127313ПО"
    assert blocks[0]["page"] == 3


def test_identity_distinguishes_same_filename_in_different_folders(tmp_path):
    """Content revisions keep an ID while different source paths do not collide."""
    first = tmp_path / "one" / "file.pdf"
    second = tmp_path / "two" / "file.pdf"
    for path in (first, second):
        path.parent.mkdir()
        path.write_bytes(b"same")
    identity = source_record(first, tmp_path)["id"]
    assert identity != source_record(second, tmp_path)["id"]
    first.write_bytes(b"revision")
    assert identity == source_record(first, tmp_path)["id"]


def test_identical_bytes_reuse_extraction_across_paths(tmp_path):
    """Renaming a source changes identity without repeating compatible extraction."""
    pytest.importorskip("docling")
    from docx import Document

    from app.infrastructure.parsing.converter import ConversionOptions, CorpusConverter

    source = tmp_path / "source"
    source.mkdir()
    original = source / "first.docx"
    document = Document()
    document.add_paragraph("Sensor calibration")
    document.save(original)
    renamed = source / "second.docx"
    renamed.write_bytes(original.read_bytes())
    parser = CorpusConverter(tmp_path / "converted", ConversionOptions(ocr="none"))
    first = parser.convert(original, source)
    second = parser.convert(renamed, source)
    assert first["id"] != second["id"]
    assert second["cached"]
    assert second["source_path"] == "second.docx"


def test_chunk_coordinates_exclude_unrelated_source_blocks():
    """Each split window points only to source units that overlap its text."""
    blocks = [
        {"text": "first " * 70, "page": 1, "section": "same", "kind": "text", "ref": "paragraph:1"},
        {
            "text": "second " * 70,
            "page": 1,
            "section": "same",
            "kind": "text",
            "ref": "paragraph:2",
        },
    ]
    chunks = chunks_from_blocks(blocks, size=120, overlap=10)
    assert chunks[0].locator == "paragraph:1"
    assert chunks[-1].locator == "paragraph:2"


def test_spreadsheet_fragments_identify_their_actual_cells(tmp_path):
    """Two data rows retain their own cell ranges and a repeated header."""
    from openpyxl import Workbook

    from app.infrastructure.parsing.index_export import spreadsheet_blocks

    book = Workbook()
    sheet = book.active
    sheet.title = "Commands"
    sheet.append(["Command", "Value"])
    sheet.append(["STATUS", 1])
    sheet.append(["RESET", 2])
    path = tmp_path / "commands.xlsx"
    book.save(path)
    book.close()
    chunks = chunks_from_blocks(spreadsheet_blocks(path))
    status = next(c for c in chunks if "STATUS" in c.text)
    reset = next(c for c in chunks if "RESET" in c.text)
    assert status.locator == "worksheet:Commands!A1:B1,Commands!A2:B2"
    assert reset.locator == "worksheet:Commands!A1:B1,Commands!A3:B3"
    assert "Command" in reset.text
