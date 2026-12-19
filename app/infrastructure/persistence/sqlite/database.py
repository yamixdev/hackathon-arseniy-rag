"""SQLite connection lifetime and schema compatibility."""

import sqlite3
from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path

SCHEMA = Path(__file__).with_name("schema.sql")


class Database:
    """Manage short-lived SQLite connections for one database."""

    def __init__(self, path: Path) -> None:
        self.path = path

    @contextmanager
    def connect(self) -> Generator[sqlite3.Connection]:
        """Enable foreign keys and close the connection on every exit path."""
        connection = sqlite3.connect(self.path, timeout=5)
        connection.row_factory = sqlite3.Row
        try:
            connection.execute("PRAGMA foreign_keys = ON")
            with connection:
                yield connection
        finally:
            connection.close()

    @contextmanager
    def transaction(self) -> Generator[sqlite3.Connection]:
        """One unit of work. Commit only when the entire write succeeds."""
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            yield db

    def initialize(self) -> None:
        """Create the schema only in a compatible or empty database."""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as connection:
            version = connection.execute("PRAGMA user_version").fetchone()[0]
            if version not in (0, 2) or (
                not version
                and connection.execute("SELECT 1 FROM sqlite_master WHERE type='table'").fetchone()
            ):
                raise RuntimeError(
                    "Unsupported database schema. Set DB_PATH to a new file and import the corpus."
                )
            connection.execute("PRAGMA journal_mode = WAL")
            connection.executescript("BEGIN;\n" + SCHEMA.read_text(encoding="utf-8") + "\nCOMMIT;")
