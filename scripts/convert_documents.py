"""Convert a file or directory into Markdown and structured Docling artifacts."""

import argparse
import json
import time
from pathlib import Path

from app.infrastructure.parsing.converter import ConversionOptions, CorpusConverter
from app.infrastructure.parsing.inventory import discover, write_json


def main() -> None:
    """Process files independently and return a nonzero exit code for incomplete work."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, default=Path("docs_source"))
    parser.add_argument("--output", type=Path, default=Path("data/converted"))
    parser.add_argument("--ocr", choices=["none", "rapidocr", "tesseract"], default="rapidocr")
    parser.add_argument("--force-ocr", action="store_true")
    parser.add_argument("--force", action="store_true", help="Ignore the conversion cache")
    parser.add_argument("--page-start", type=int, default=1)
    parser.add_argument("--page-end", type=int, default=2_147_483_647)
    parser.add_argument("--artifacts-path", type=Path)
    parser.add_argument("--manifest", type=Path, default=Path("data/corpus-manifest.json"))
    args = parser.parse_args()
    if not 1 <= args.page_start <= args.page_end:
        parser.error("Require 1 <= page-start <= page-end")
    if args.force_ocr and args.ocr == "none":
        parser.error("--force-ocr requires an OCR engine")
    started = time.monotonic()
    converter = CorpusConverter(
        args.output,
        ConversionOptions(
            ocr=args.ocr,
            force_ocr=args.force_ocr,
            page_start=args.page_start,
            page_end=args.page_end,
            artifacts_path=str(args.artifacts_path.resolve()) if args.artifacts_path else None,
        ),
    )
    root = args.input if args.input.is_dir() else args.input.parent
    results = []
    manifest = {}
    if args.manifest.exists():
        manifest = {
            item["source_path"]: item
            for item in json.loads(args.manifest.read_text(encoding="utf-8"))["documents"]
        }
    for path in discover(args.input):
        try:
            from app.infrastructure.parsing.inventory import file_hash

            entry = manifest.get(path.relative_to(root).as_posix(), {})
            blank_pages = (
                tuple(entry.get("verified_blank_pages", []))
                if entry.get("sha256") == file_hash(path)
                else ()
            )
            item = converter.convert(path, root, force=args.force, verified_blank_pages=blank_pages)
            print(f"{path.name}: {item['status']}; cached={item['cached']}", flush=True)
        except Exception as exc:  # noqa: BLE001 - isolate parser failures per document
            item = {
                "source_path": path.relative_to(root).as_posix(),
                "status": "error",
                "error": str(exc),
            }
            print(f"{path.name}: error: {exc}", flush=True)
        results.append(item)
    write_json(
        args.output / "report.json",
        {
            "elapsed_seconds": round(time.monotonic() - started, 3),
            "documents": results,
        },
    )
    if not results or any(item["status"] != "success" for item in results):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
