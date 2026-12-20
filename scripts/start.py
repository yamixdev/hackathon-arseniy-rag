"""Prepare optional source documents, then replace this process with the API server."""

import os
from importlib.metadata import PackageNotFoundError

from app.application.errors import ApplicationError
from app.bootstrap.config import Settings
from app.presentation.cli.start import arguments

DEFAULT_COMMAND = ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]


def main(argv: list[str] | None = None) -> None:
    """Accept Docker flags or environment variables and fail before serving bad input."""
    parser, args = arguments(argv)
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
    except (OSError, ValueError, KeyError, ApplicationError) as exc:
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
    if command[0] == "uvicorn" and "--no-access-log" not in command:
        command = [*command, "--no-access-log"]
    execute_command(command)


def execute_command(command: list[str]) -> None:
    """Keep the Windows server in its managed interpreter; replace the process on POSIX."""
    if os.name == "nt" and command[0] == "uvicorn":
        import uvicorn

        uvicorn.main(command[1:])
    else:
        os.execvp(command[0], command)


if __name__ == "__main__":
    main()
