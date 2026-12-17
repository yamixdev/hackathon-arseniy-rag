"""Prepare optional source documents, then replace this process with the API server."""

import argparse
import os
from importlib.metadata import PackageNotFoundError
from pathlib import Path

from app.bootstrap.config import Settings

DEFAULT_COMMAND = ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]


def main(argv: list[str] | None = None) -> None:
    """Accept Docker flags or environment variables and fail before serving bad input."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--documents-dir", type=Path, default=os.environ.get("RAG_DOCUMENTS_PATH") or None
    )
    parser.add_argument("--corpus-id", default=os.environ.get("RAG_CORPUS_ID", "default"))
    parser.add_argument("--visibility", default=os.environ.get("RAG_DOCUMENT_VISIBILITY", "shared"))
    parser.add_argument(
        "--manifest", type=Path, default=os.environ.get("RAG_CORPUS_MANIFEST") or None
    )
    parser.add_argument("--workdir", type=Path)
    parser.add_argument(
        "--ocr", choices=["none", "rapidocr"], default=os.environ.get("RAG_OCR_ENGINE", "rapidocr")
    )
    parser.add_argument("--force-ocr", action="store_true")
    parser.add_argument("--force", action="store_true")
    parser.add_argument("--prepare-only", action="store_true", help="Prepare the index and exit")
    parser.add_argument("command", nargs=argparse.REMAINDER)
    args = parser.parse_args(argv)
    if args.force_ocr and args.ocr == "none":
        parser.error("--force-ocr requires OCR")
    settings = Settings()
    try:
        if args.documents_dir is not None:
            from app.bootstrap.ingestion import ingest_directory
            from app.infrastructure.parsing.converter import ConversionOptions

            print(f"Preparing corpus from {args.documents_dir} before API startup", flush=True)
            ingest_directory(
                args.documents_dir,
                args.workdir or settings.db_path.parent / "ingestion",
                settings.db_path,
                visibility=args.visibility,
                corpus_id=args.corpus_id,
                manifest_path=args.manifest,
                options=ConversionOptions(ocr=args.ocr, force_ocr=args.force_ocr),
                force=args.force,
            )
        elif os.environ.get("RAG_DEMO") == "1":
            from app.infrastructure.persistence.sqlite.database import Database
            from app.infrastructure.persistence.sqlite.demo import DEMO_DOCUMENTS
            from app.infrastructure.persistence.sqlite.documents import Documents

            database = Database(settings.db_path)
            database.initialize()
            Documents(database).import_documents(DEMO_DOCUMENTS, if_empty=True)
    except PackageNotFoundError:
        parser.error("Parsing dependencies are missing; rebuild with --build-arg INSTALL_PARSING=1")
    except (OSError, ValueError, KeyError) as exc:
        from app.infrastructure.persistence.sqlite.database import Database
        from app.infrastructure.persistence.sqlite.knowledge import Knowledge

        if (
            args.prepare_only
            or not settings.db_path.is_file()
            or not Knowledge(Database(settings.db_path)).stats(args.corpus_id)["chunks"]
        ):
            parser.error(str(exc))
        print("Import failed. Serving last published index.", flush=True)
    if args.prepare_only:
        return
    command = args.command or DEFAULT_COMMAND
    if command[0] == "--":
        command = command[1:]
    if not command:
        parser.error("Server command is empty")
    os.execvp(command[0], command)


if __name__ == "__main__":
    main()
