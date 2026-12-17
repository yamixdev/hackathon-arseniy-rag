"""Export reviewed parser results to the existing index import format."""

import argparse
import json
from pathlib import Path

from app.infrastructure.parsing.index_export import export_documents
from app.infrastructure.parsing.inventory import write_json


def main() -> None:
    """Reject unknown visibility and stale artifacts before writing an index."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, default=Path("data/corpus-manifest.json"))
    parser.add_argument("--converted", type=Path, default=Path("data/converted"))
    parser.add_argument("--source-root", type=Path, default=Path("docs_source"))
    parser.add_argument("--output", type=Path, default=Path("data/index.json"))
    parser.add_argument("--chunk-size", type=int, default=1800)
    parser.add_argument("--overlap", type=int, default=200)
    args = parser.parse_args()
    try:
        documents = export_documents(
            json.loads(args.manifest.read_text(encoding="utf-8")),
            args.converted,
            args.source_root,
            args.chunk_size,
            args.overlap,
        )
    except (OSError, ValueError, KeyError) as exc:
        parser.error(str(exc))
    write_json(args.output, [d.model_dump(mode="json") for d in documents])
    print(f"Exported: {len(documents)} documents; {sum(len(d.chunks) for d in documents)} chunks")


if __name__ == "__main__":
    main()
