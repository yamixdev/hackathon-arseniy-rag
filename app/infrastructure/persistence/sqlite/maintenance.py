"""Maintenance commands for the SQLite full-text index."""

from app.infrastructure.persistence.sqlite.database import Database


class IndexMaintenance:
    """Rebuild the search projection without depending on document lifecycle commands."""

    def __init__(self, database: Database) -> None:
        """Bind explicit index maintenance to its database."""
        self.db = database

    def rebuild(self) -> None:
        """Regenerate the FTS5 projection from stored document fragments."""
        with self.db.connect() as db:
            db.execute("INSERT INTO chunks_fts (chunks_fts) VALUES ('rebuild')")
