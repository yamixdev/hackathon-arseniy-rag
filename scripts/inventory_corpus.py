"""Create a local source manifest; company visibility requires human review."""

import argparse
import json
from pathlib import Path

from app.infrastructure.parsing.inventory import build_manifest, write_json


def main() -> None:
    """Inspect the corpus and preserve manually reviewed fields on refresh."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, default=Path("docs_source"))
    parser.add_argument("--output", type=Path, default=Path("data/corpus-manifest.json"))
    args = parser.parse_args()
    previous = {}
    if args.output.exists():
        previous = json.loads(args.output.read_text(encoding="utf-8"))
    manifest = build_manifest(args.input, previous)
    records, failures = manifest["documents"], manifest["errors"]
    write_json(args.output, manifest)
    print(f"Inspected: {len(records)}; failed: {len(failures)}; manifest: {args.output}")
    if failures or not records:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
