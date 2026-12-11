"""Create a local source manifest; company visibility requires human review."""

import argparse
import json
from pathlib import Path

from app.parsing.inventory import discover, inspect_source, write_json


def main() -> None:
    """Inspect the corpus and preserve manually reviewed fields on refresh."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, default=Path("docs_source"))
    parser.add_argument("--output", type=Path, default=Path("data/corpus-manifest.json"))
    args = parser.parse_args()
    root = args.input if args.input.is_dir() else args.input.parent
    previous = {}
    if args.output.exists():
        previous = {
            item["source_path"]: item
            for item in json.loads(args.output.read_text(encoding="utf-8"))["documents"]
        }
    records = []
    failures = []
    for path in discover(args.input):
        try:
            record = inspect_source(path, root)
            old = previous.get(record["source_path"], {})
            for field in ("id", "title", "doc_type", "visibility", "doc_date", "counterparty"):
                if field in old:
                    record[field] = old[field]
            if old.get("sha256") == record["sha256"] and "verified_blank_pages" in old:
                record["verified_blank_pages"] = old["verified_blank_pages"]
            records.append(record)
        except Exception as exc:  # noqa: BLE001 - isolate damaged files in a batch
            failures.append({"source_path": path.relative_to(root).as_posix(), "error": str(exc)})
    write_json(args.output, {"documents": records, "errors": failures})
    print(f"Inspected: {len(records)}; failed: {len(failures)}; manifest: {args.output}")
    if failures or not records:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
