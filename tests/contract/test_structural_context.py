"""Exercise structural evidence through import, search and answer boundaries."""

import asyncio
from dataclasses import replace

import pytest

from app.application.answering import AnswerQuestion
from app.application.models import AskCommand
from app.application.retrieval import build_evidence
from app.domain.evidence import Fragment
from app.infrastructure.index_models import IndexedDocument
from app.infrastructure.parsing.index_export import chunks_from_blocks
from app.infrastructure.persistence.sqlite.database import Database
from app.infrastructure.persistence.sqlite.documents import Documents
from app.infrastructure.persistence.sqlite.knowledge import Knowledge, terms


def block(text, page, kind="text", level=None, ref=None):
    return {"text": text, "page": page, "section": None, "kind": kind, "level": level, "ref": ref}


def test_linked_table_header_keeps_its_own_page_in_the_answer(tmp_path):
    blocks = [
        block(
            "| Sensor | IPS name | Combine number |\n| --- | --- | --- |\n| Temperature | temp | 200 |",
            1,
            "table",
            ref="#/tables/0",
        ),
        {
            **block(
                "| Authorized key | active_key | 201 |\n| --- | --- | --- |",
                2,
                "table",
                ref="#/tables/1",
            ),
            "context_refs": ["#/tables/0"],
        },
    ]
    database = Database(tmp_path / "tables.db")
    database.initialize()
    Documents(database).import_documents(
        [
            IndexedDocument(
                id="guide",
                title="Guide",
                source_path="guide.pdf",
                visibility=["shared"],
                chunks=chunks_from_blocks(blocks),
            )
        ],
        if_empty=False,
    )
    answer = asyncio.run(
        AnswerQuestion(Knowledge(database), tokenize=terms).answer(AskCommand("Authorized key"))
    )
    assert answer.status == "ok"
    assert {source.page for source in answer.sources} == {1, 2}
    assert any("IPS name" in source.snippet and source.page == 1 for source in answer.sources)


def test_nested_field_keeps_complementary_parent_parameters(tmp_path):
    blocks = [
        block("NovaCombine v.7.2", 1, "section_header", 1, "#/texts/0"),
        block("Login", 2, "section_header", 2, "#/texts/1"),
        block("Protocol version is 1.", 2, ref="#/texts/2"),
        block("Flags", 2, "section_header", 3, "#/texts/3"),
        block("Upper bits identify ID, lower bits identify Pwd.", 2, ref="#/texts/4"),
    ]
    database = Database(tmp_path / "fields.db")
    database.initialize()
    Documents(database).import_documents(
        [
            IndexedDocument(
                id="nova",
                title="NovaCombine",
                source_path="nova.pdf",
                visibility=["shared"],
                chunks=chunks_from_blocks(blocks),
            )
        ],
        if_empty=False,
    )
    answer = asyncio.run(
        AnswerQuestion(Knowledge(database), tokenize=terms).answer(
            AskCommand("NovaCombine Flags bits")
        )
    )
    assert "Protocol version is 1" in answer.answer_md
    assert "lower bits identify Pwd" in answer.answer_md


def test_evidence_budget_reserves_space_for_a_complementary_fact():
    passages = [
        Fragment(number, "guide", "Guide", "shared", "other", number, str(number), text, 1, 1)
        for number, text in enumerate(["Voltage 5 V", "Voltage 12 V", "Current 2 A"], 1)
    ]
    evidence = build_evidence("voltage current", passages, 2)
    assert {fragment.chunk_id for fragment in evidence.fragments} == {1, 3}


def test_comparison_reserves_both_tables_instead_of_a_protocol_overview():
    def fragment(number, text):
        return Fragment(number, "guide", "Guide", "shared", "other", number, None, text, 1, 1)

    egts = replace(
        fragment(1, "Authorized key: unsupported"), context=(fragment(2, "EGTS sensor mapping"),)
    )
    overview = fragment(3, "Wialon IPS protocol overview")
    combine = replace(
        fragment(4, "Authorized key: key_name / 201"),
        context=(fragment(5, "WialonIPS WialonCombine sensor mapping"),),
    )
    evidence = build_evidence(
        "Authorized key Wialon IPS Wialon Combine EGTS", [egts, overview, combine], 4
    )
    assert {item.chunk_id for item in evidence.fragments} == {1, 2, 4, 5}


def test_table_subject_and_attribute_beat_generic_device_support():
    def fragment(number, text):
        return Fragment(number, "guide", "Guide", "shared", "other", number, None, text, 1, 1)

    ips = replace(
        fragment(1, "Текущий авторизованный ключ: active_key 201"),
        context=(fragment(2, "WialonIPS WialonCombine: параметры датчиков"),),
    )
    overview = fragment(3, "Протокол поддерживает EGTS для ВЕГА МТ; таблица описания устройств")
    egts = replace(
        fragment(4, "Текущий авторизованный ключ: не поддерживается"),
        context=(fragment(5, "Датчик в протоколе EGTS"),),
    )
    evidence = build_evidence(
        "Как представлен текущий авторизованный ключ в Wialon IPS и Wialon Combine и поддерживается ли он в EGTS по таблицам ВЕГА МТ?",
        [ips, overview, egts],
        4,
        tokenize=terms,
    )
    assert {item.chunk_id for item in evidence.fragments} == {1, 2, 4, 5}


def test_parent_context_obeys_the_same_text_window_budget():
    parent = Fragment(2, "guide", "Guide", "shared", "other", 1, None, "sensor " * 1000, 1, 1)
    child = replace(
        Fragment(1, "guide", "Guide", "shared", "other", 2, None, "sensor details", 1, 1),
        context=(parent,),
    )
    evidence = build_evidence("sensor", [child], 2)
    assert len(evidence.fragments) == 2
    assert all(len(item.text) <= 3600 for item in evidence.fragments)
    assert all(not item.context for item in evidence.fragments)


def test_partially_used_budget_keeps_the_next_primary_source():
    first = Fragment(1, "first", "First", "shared", "other", 1, None, "voltage", 1, 1)
    second = replace(first, chunk_id=2, doc_id="second", text="current")
    parent = replace(second, chunk_id=3, text="units")
    result = build_evidence("voltage current", [first, replace(second, context=(parent,))], 2)
    assert {item.chunk_id for item in result.fragments} == {1, 2}


@pytest.mark.parametrize(
    "change",
    [
        {"doc_id": "other"},
        {"revision": "old"},
        {"visibility": ("private",)},
        {"section": "Aurora 2.6"},
    ],
)
def test_context_cannot_cross_document_revision_permissions_or_version(change):
    child = Fragment(
        1,
        "guide",
        "Guide",
        "shared",
        "other",
        2,
        "Aurora 2.5",
        "Password code",
        1,
        1,
        revision="current",
    )
    context = replace(child, chunk_id=2, text="forbidden context", **change)
    evidence = build_evidence("Aurora 2.5 password", [replace(child, context=(context,))], 8)
    assert all("forbidden context" not in item.text for item in evidence.fragments)


def test_named_protocol_section_precedes_another_protocols_device_overview():
    ips_root = Fragment(
        11,
        "guide",
        "Guide",
        "shared",
        "other",
        1,
        "Wialon IPS v.2.0",
        "Wialon IPS v.2.0 protocol",
        1,
        1,
    )
    combine_root = replace(
        ips_root,
        chunk_id=12,
        section="Wialon Combine v.1.0.3",
        text="Wialon Combine v.1.0.3 protocol",
    )
    ips = replace(
        ips_root,
        chunk_id=1,
        page=2,
        text="В устройствах ВЕГА МТ не используется протокол UDP",
        context=(ips_root,),
    )
    combine = replace(
        combine_root,
        chunk_id=2,
        page=3,
        text="Используют устройства ВЕГА МТ UDP в протоколе Combine",
        context=(combine_root,),
    )
    evidence = build_evidence(
        "Используют ли устройства ВЕГА МТ UDP для Wialon IPS?", [combine, ips], 2, tokenize=terms
    )
    assert {item.chunk_id for item in evidence.fragments} == {1, 11}
