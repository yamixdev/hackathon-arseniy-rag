"""Check startup ordering and actual folder-to-database ingestion."""

import json
from pathlib import Path

import pytest

from app.bootstrap.config import Settings
from app.bootstrap.ingestion import ingest_directory
from app.infrastructure.parsing.inventory import source_record, write_json
from app.infrastructure.persistence.sqlite.database import Database
from app.infrastructure.persistence.sqlite.knowledge import Knowledge
from scripts import start


@pytest.fixture
def startup_settings(tmp_path, monkeypatch):
    """Keep startup tests independent of local environment and production databases."""
    settings = Settings(db_path=tmp_path / "state/kb.db", _env_file=None)
    monkeypatch.setattr(start, "Settings", lambda: settings)
    for key in ("RAG_DOCUMENTS_PATH", "RAG_DEMO", "RAG_CORPUS_MANIFEST", "RAG_DOCUMENT_VISIBILITY"):
        monkeypatch.delenv(key, raising=False)
    return settings


def test_default_startup_executes_server_command(startup_settings, monkeypatch):
    """Run the API without requiring parsing packages or creating a database."""
    calls = []
    monkeypatch.setattr(start, "execute_command", lambda command: calls.append(command))
    start.main([])
    assert calls == [[*start.DEFAULT_COMMAND, "--no-access-log"]]
    assert not startup_settings.db_path.exists()


def test_demo_preparation_is_idempotent(startup_settings, monkeypatch):
    """Keep the existing demo startup path usable without source documents."""
    monkeypatch.setenv("RAG_DEMO", "1")
    start.main(["--prepare-only"])
    start.main(["--prepare-only"])
    assert Knowledge(Database(startup_settings.db_path)).stats()["documents"] == 4


def test_source_preparation_precedes_server_and_overrides_demo(startup_settings, monkeypatch):
    """Pass Docker flags through while retaining uvicorn's own command arguments."""
    calls = []
    monkeypatch.setenv("RAG_DOCUMENTS_PATH", "/documents")
    monkeypatch.setenv("RAG_DOCUMENT_VISIBILITY", "mielta,smartagro")
    monkeypatch.setenv("RAG_DEMO", "1")
    monkeypatch.setattr(
        "app.bootstrap.ingestion.ingest_directory",
        lambda source, workdir, db, **kwargs: calls.append(("prepare", str(source), kwargs)),
    )
    monkeypatch.setattr(start, "execute_command", lambda cmd: calls.append(("exec", cmd)))
    start.main(
        ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8123", "--no-access-log"]
    )
    assert calls[0][0] == "prepare"
    assert Path(calls[0][1]) == Path("/documents")
    assert calls[0][2]["visibility"] == "mielta,smartagro"
    assert calls[1] == (
        "exec",
        ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8123", "--no-access-log"],
    )
    assert not startup_settings.db_path.exists()


def test_bad_input_never_starts_api(startup_settings, monkeypatch, tmp_path):
    """An invalid input mount must fail startup rather than silently serve an old index."""
    calls = []
    monkeypatch.setattr(start, "execute_command", lambda *args: calls.append(args))
    with pytest.raises(SystemExit) as exc:
        start.main(["--documents-dir", str(tmp_path / "missing")])
    assert exc.value.code == 2
    assert not calls


@pytest.fixture
def office_corpus(tmp_path):
    """Generate small files for real conversion without downloading OCR models."""
    pytest.importorskip("docling")
    from docx import Document
    from openpyxl import Workbook

    source = tmp_path / "documents"
    source.mkdir()
    document = Document()
    document.add_heading("Регламент", 1)
    document.add_paragraph("Проверка питания выполняется перед подключением терминала.")
    document.save(source / "guide.docx")
    book = Workbook()
    book.active.title = "Команды"
    book.active.append(["Команда", "Описание"])
    book.active.append(["STATUS", "Проверка состояния"])
    book.save(source / "commands.xlsx")
    return source, tmp_path / "state/ingestion", tmp_path / "state/kb.db"


def test_real_folder_ingestion_reuses_cache_and_updates_changed_source(office_corpus):
    """Verify parsed content through the existing search and database import."""
    from docx import Document

    source, state, db = office_corpus
    first = ingest_directory(source, state, db, visibility="mielta")
    assert first["documents"] == 2 and first["cached"] == 0
    second = ingest_directory(source, state, db, visibility="mielta")
    assert second["cached"] == 2
    kb = Knowledge(Database(db))
    assert kb.stats()["documents"] == 2
    assert kb.stats()["chunks"] == first["chunks"]
    assert kb.search("STATUS", company="mielta")[0].section == "Команды"
    assert not kb.search("STATUS", company="smartagro")
    document = Document(source / "guide.docx")
    document.add_paragraph("Новая инструкция: проверяйте предохранитель.")
    document.save(source / "guide.docx")
    third = ingest_directory(source, state, db, visibility="mielta")
    assert third["cached"] == 1
    assert kb.search("предохранитель", company="mielta")
    assert kb.stats()["documents"] == 2
    fourth = ingest_directory(source, state, db, visibility="smartagro")
    assert fourth["cached"] == 2
    assert kb.search("STATUS", company="smartagro")
    assert not kb.search("STATUS", company="mielta")


def test_sidecar_preserves_reviewed_visibility_over_folder_default(office_corpus):
    """Allow individual documents to retain their reviewed scope on each restart."""
    source, state, db = office_corpus
    entry = source_record(source / "guide.docx", source)
    entry["visibility"] = ["smartagro"]
    write_json(source / "corpus-manifest.json", {"documents": [entry]})
    ingest_directory(source, state, db, visibility="mielta")
    kb = Knowledge(Database(db))
    assert kb.search("питания", company="smartagro")
    assert not kb.search("питания", company="mielta")
    assert kb.search("STATUS", company="mielta")


def test_corrupt_file_leaves_existing_database_unchanged(office_corpus):
    """Never import only the good subset of an accidentally broken source folder."""
    source, state, db = office_corpus
    ingest_directory(source, state, db)
    before = Knowledge(Database(db)).stats()
    (source / "corrupt.pdf").write_bytes(b"not a PDF")
    with pytest.raises(ValueError, match="unreadable corpus"):
        ingest_directory(source, state, db)
    assert Knowledge(Database(db)).stats() == before
    manifest = json.loads((state / "corpus-manifest.json").read_text(encoding="utf-8"))
    assert manifest["errors"][0]["source_path"] == "corrupt.pdf"


def test_partial_conversion_leaves_existing_database_unchanged(office_corpus, monkeypatch):
    """Do not start a batch import when a converter reports missing content."""
    source, state, db = office_corpus
    ingest_directory(source, state, db)
    before = Knowledge(Database(db)).stats()
    monkeypatch.setattr(
        "app.bootstrap.ingestion.CorpusConverter.convert",
        lambda *args, **kwargs: {"status": "partial_success", "cached": False},
    )
    with pytest.raises(ValueError, match="conversion is incomplete"):
        ingest_directory(source, state, db)
    assert Knowledge(Database(db)).stats() == before


def test_rapidocr_uses_writable_model_cache(tmp_path, monkeypatch):
    """Keep model downloads away from the root-owned Python installation in Docker."""
    pytest.importorskip("docling")
    from docling.datamodel.base_models import InputFormat

    from app.infrastructure.parsing.converter import ConversionOptions, make_converter

    cache = tmp_path / "models"
    monkeypatch.setenv("RAPIDOCR_MODEL_DIR", str(cache))
    converter = make_converter(ConversionOptions())
    pipeline = converter.format_to_options[InputFormat.PDF].pipeline_options
    from docling.datamodel.pipeline_options import PdfPipelineOptions, RapidOcrOptions

    assert isinstance(pipeline, PdfPipelineOptions)
    assert isinstance(pipeline.ocr_options, RapidOcrOptions)
    assert pipeline.ocr_options.rapidocr_params["Global.model_root_dir"] == str(cache.resolve())


def test_folder_sync_removes_missing_documents_and_keeps_other_imports(tmp_path):
    from app.infrastructure.index_models import IndexedChunk, IndexedDocument
    from app.infrastructure.persistence.sqlite.documents import Documents

    def document(identifier, text):
        return IndexedDocument(
            id=identifier,
            title=identifier,
            source_path=f"{identifier}.pdf",
            visibility=["shared"],
            chunks=[IndexedChunk(text=text)],
        )

    db = Database(tmp_path / "kb.db")
    db.initialize()
    documents = Documents(db)
    removed = document("old", "Устаревший фрагмент.")
    kept = document("current", "Актуальный фрагмент.")
    other = document("other", "Загружен отдельно.")
    documents.import_documents([other], if_empty=False)
    documents.import_documents([kept, removed], if_empty=False, source_root="/documents")
    documents.import_documents([kept], if_empty=False, source_root="/documents")
    assert documents.get("old") is None
    assert documents.get("current") is not None
    assert documents.get("other") is not None
    assert not Knowledge(db).search("Устаревший")


def test_company_subfolders_and_manifest_override(tmp_path):
    from openpyxl import Workbook

    from app.infrastructure.parsing.inventory import build_manifest

    (tmp_path / "mielta").mkdir()
    (tmp_path / "shared").mkdir()
    for name in ("guide.xlsx", "mielta/contract.xlsx", "shared/notes.xlsx"):
        book = Workbook()
        book.active.append(["Пример"])
        book.save(tmp_path / name)
        book.close()

    manifest = build_manifest(tmp_path, default_visibility=["smartagro"])
    records = {doc["source_path"]: doc["visibility"] for doc in manifest["documents"]}
    assert records == {
        "guide.xlsx": ["smartagro"],
        "mielta/contract.xlsx": ["mielta"],
        "shared/notes.xlsx": ["shared"],
    }
    reviewed = {
        "documents": [{"source_path": "mielta/contract.xlsx", "visibility": ["agrodinamika"]}]
    }
    revised = build_manifest(tmp_path, reviewed, default_visibility=["smartagro"])
    record = next(
        doc for doc in revised["documents"] if doc["source_path"] == "mielta/contract.xlsx"
    )
    assert record["visibility"] == ["agrodinamika"]


def test_shared_visibility_cannot_be_combined_with_a_company():
    from app.bootstrap.ingestion import parse_visibility

    with pytest.raises(ValueError, match="shared"):
        parse_visibility("shared,mielta")


def test_reviewed_id_and_failed_access_restriction(office_corpus):
    """Retain an explicit identity and narrow access even when another document fails."""
    source, state, path = office_corpus
    entry = source_record(source / "commands.xlsx", source)
    entry.update(id="commands", visibility=["shared"], owner="mielta")
    sidecar = source / "corpus-manifest.json"
    write_json(sidecar, {"documents": [entry]})
    ingest_directory(source, state, path)
    kb = Knowledge(Database(path))
    hit = kb.search("STATUS", company="smartagro")[0]
    assert hit.doc_id == "commands" and hit.owner == "mielta"
    assert hit.locator is not None
    assert "A2:B2" in hit.locator
    entry["visibility"] = ["mielta"]
    write_json(sidecar, {"documents": [entry]})
    (source / "bad.pdf").write_bytes(b"bad")
    with pytest.raises(ValueError):
        ingest_directory(source, state, path)
    assert not kb.search("STATUS", company="smartagro")
    assert kb.search("STATUS", company="mielta")


def test_partial_sidecar_preserves_published_scope(office_corpus):
    """Unrelated overrides cannot grant access to existing private documents."""
    source, state, path = office_corpus
    entry = source_record(source / "commands.xlsx", source)
    entry["visibility"] = ["mielta"]
    write_json(state / "corpus-manifest.json", {"documents": [entry]})
    ingest_directory(source, state, path)
    write_json(
        source / "corpus-manifest.json",
        {"documents": [{"source_path": "guide.docx", "title": "Reviewed guide"}]},
    )
    ingest_directory(source, state, path)
    knowledge = Knowledge(Database(path))
    assert knowledge.search("STATUS", "mielta")
    assert not knowledge.search("STATUS", "smartagro")
