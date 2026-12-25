"""Exercise structural evidence through import, search and answer boundaries."""

import asyncio

import pytest
from pypdf import PdfWriter

from app.application.answering import AnswerQuestion
from app.application.models import AskCommand
from app.infrastructure.index_models import IndexedChunk, IndexedDocument
from app.infrastructure.parsing.index_export import chunks_from_blocks, export_documents
from app.infrastructure.parsing.inventory import file_hash, source_record, write_json
from app.infrastructure.persistence.sqlite.database import Database
from app.infrastructure.persistence.sqlite.documents import Documents
from app.infrastructure.persistence.sqlite.knowledge import Knowledge, terms


def block(text, page, kind="text", level=None, ref=None):
    return {"text": text, "page": page, "section": None, "kind": kind, "level": level, "ref": ref}


def test_versioned_parent_is_preserved_in_nested_section(tmp_path):
    blocks = [
        block("Aurora protocol v.2.5", 1, "section_header", 1, "#/texts/0"),
        block("Login codes", 2, "section_header", 2, "#/texts/1"),
        block("Login code 01 means invalid password.", 2, ref="#/texts/2"),
    ]
    database = Database(tmp_path / "context.db")
    database.initialize()
    Documents(database).import_documents(
        [
            IndexedDocument(
                id="guide",
                title="Aurora",
                source_path="guide.pdf",
                visibility=["shared"],
                chunks=chunks_from_blocks(blocks),
            )
        ],
        if_empty=False,
    )
    runner = AnswerQuestion(Knowledge(database), tokenize=terms)
    result = asyncio.run(runner.answer(AskCommand("Aurora 2.5 Login code")))
    assert result.status == "ok"
    assert any("01 means invalid password" in source.snippet for source in result.sources)
    assert any(source.page == 2 and "2.5" in (source.section or "") for source in result.sources)


@pytest.mark.parametrize("separate_chapters", [False, True])
def test_export_detects_table_continuation_across_pdf_pages(tmp_path, separate_chapters):
    source = tmp_path / "source"
    source.mkdir()
    path = source / "guide.pdf"
    writer = PdfWriter()
    writer.add_blank_page(600, 800)
    writer.add_blank_page(600, 800)
    writer.write(path)
    entry = {**source_record(path, source), "visibility": ["shared"], "format": "pdf"}
    directory = tmp_path / "converted" / entry["id"]
    directory.mkdir(parents=True)
    blocks = [
        {
            **block(
                "| Sensor | Name | Number |\n| --- | --- | --- |\n| Temperature | temp | 200 |",
                1,
                "table",
                ref="#/tables/0",
            ),
            "section": "Mappings",
        },
        {
            **block(
                "| Authorized key | active_key | 201 |\n| --- | --- | --- |",
                2,
                "table",
                ref="#/tables/1",
            ),
            "section": "Mappings",
        },
    ]
    tables = [
        {
            "data": {"num_cols": 3},
            "prov": [
                {
                    "page_no": page,
                    "bbox": {
                        "l": 50,
                        "r": 550,
                        "t": top,
                        "b": bottom,
                        "coord_origin": "BOTTOMLEFT",
                    },
                }
            ],
        }
        for page, top, bottom in [(1, 650, 50), (2, 750, 100)]
    ]
    if separate_chapters:
        blocks = [
            block("Protocol v.2.5", 1, "section_header", 1, "#/texts/0"),
            blocks[0],
            block("Protocol v.2.6", 2, "section_header", 1, "#/texts/1"),
            blocks[1],
        ]
    write_json(directory / "blocks.json", blocks)
    write_json(
        directory / "document.docling.json",
        {
            "texts": [],
            "tables": tables,
            "pages": {"1": {"size": {"height": 800}}, "2": {"size": {"height": 800}}},
        },
    )
    (directory / "document.md").write_text("Table", encoding="utf-8")
    write_json(
        directory / "metadata.json",
        {
            **entry,
            "status": "success",
            "complete": True,
            "pages": 2,
            "ocr_used": False,
            "artifact_hashes": {
                name: file_hash(directory / name)
                for name in ["document.md", "document.docling.json", "blocks.json"]
            },
        },
    )
    exported = export_documents({"documents": [entry]}, directory.parent, source)
    if separate_chapters:
        assert "#/tables/0" not in exported[0].chunks[-1].context_refs
    else:
        assert exported[0].chunks[1].context_refs == ["#/tables/0"]


def test_lexical_variants_retrieve_dimensions_without_lowering_threshold(tmp_path):
    database = Database(tmp_path / "lexicon.db")
    database.initialize()
    Documents(database).import_documents(
        [
            IndexedDocument(
                id="device",
                title="Aurora",
                source_path="device.pdf",
                visibility=["shared"],
                chunks=[IndexedChunk(text="Габаритные размеры 80 мм.")],
            )
        ],
        if_empty=False,
    )
    answer = asyncio.run(
        AnswerQuestion(Knowledge(database), tokenize=terms).answer(AskCommand("Aurora габариты"))
    )
    assert answer.status == "ok"
    assert "80" in answer.answer_md


def test_table_references_do_not_resolve_into_another_document(tmp_path):
    database = Database(tmp_path / "private.db")
    database.initialize()
    Documents(database).import_documents(
        [
            IndexedDocument(
                id="private",
                title="Private",
                source_path="secret.pdf",
                visibility=["smartagro"],
                chunks=[IndexedChunk(text="PRIVATE HEADER", locator="#/tables/0", page=1)],
            ),
            IndexedDocument(
                id="public",
                title="Public",
                source_path="public.pdf",
                visibility=["shared"],
                chunks=[
                    IndexedChunk(
                        text="Authorized key mapping",
                        locator="#/tables/1",
                        page=2,
                        context_refs=["#/tables/0"],
                    )
                ],
            ),
        ],
        if_empty=False,
    )
    answer = asyncio.run(
        AnswerQuestion(Knowledge(database), tokenize=terms).answer(AskCommand("Authorized key"))
    )
    assert answer.status == "ok"
    assert "PRIVATE HEADER" not in answer.answer_md
    assert {source.doc_id for source in answer.sources} == {"public"}
