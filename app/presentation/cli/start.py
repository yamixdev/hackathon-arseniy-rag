"""Command line syntax for index preparation and service startup."""

import argparse
import os
from pathlib import Path


def arguments(argv: list[str] | None) -> tuple[argparse.ArgumentParser, argparse.Namespace]:
    """Parse environment defaults before constructing any drivers."""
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
    return parser, args
