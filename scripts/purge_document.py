"""Permanently remove a previously deleted document while the service is offline."""

import argparse

from app.bootstrap.config import Settings
from app.infrastructure.persistence.sqlite.database import Database
from app.infrastructure.persistence.sqlite.documents import Documents


def main() -> None:
    """Remove a confirmed soft-deleted document while the service is offline."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("doc_id")
    parser.add_argument("--corpus-id", default="default")
    parser.add_argument("--confirm", required=True, action="store_true")
    args = parser.parse_args()
    db = Database(Settings().db_path)
    db.initialize()
    if not Documents(db).purge(args.doc_id, args.corpus_id):
        parser.error("No deleted document with this id")


if __name__ == "__main__":
    main()
