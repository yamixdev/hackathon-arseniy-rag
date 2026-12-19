"""Validate and load prepared records into an isolated SQLite corpus."""

import argparse
from pathlib import Path

from pydantic import TypeAdapter, ValidationError

from app.bootstrap.config import Settings
from app.infrastructure.index_models import IndexedDocument
from app.infrastructure.persistence.sqlite.database import Database
from app.infrastructure.persistence.sqlite.demo import DEMO_DOCUMENTS
from app.infrastructure.persistence.sqlite.documents import Documents


def main() -> None:
    """Read command arguments, validate index input and publish the complete set."""
    parser = argparse.ArgumentParser(description="Загрузить подготовленные фрагменты в SQLite.")
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--demo", action="store_true", help="Загрузить синтетические документы")
    source.add_argument("--file", type=Path, help="JSON-массив документов с фрагментами")
    parser.add_argument("--corpus-id", default="default")
    parser.add_argument("--db-path", type=Path)
    parser.add_argument("--if-empty", action="store_true", help="Загрузить только в пустую базу")
    args = parser.parse_args()
    settings = Settings()
    if args.demo:
        documents = DEMO_DOCUMENTS
    else:
        try:
            documents = TypeAdapter(list[IndexedDocument]).validate_json(args.file.read_bytes())
        except (OSError, ValidationError):
            parser.error("Не удалось прочитать JSON с документами. Проверьте формат и путь.")
    if len({document.id for document in documents}) != len(documents):
        parser.error("Идентификаторы документов внутри файла должны быть уникальными.")
    database = Database(args.db_path or settings.db_path)
    database.initialize()
    count = Documents(database).import_documents(
        documents, if_empty=args.if_empty or args.demo, corpus_id=args.corpus_id
    )
    print(f"Загружено документов: {count}")


if __name__ == "__main__":
    main()
