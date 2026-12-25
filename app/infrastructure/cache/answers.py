"""Best-effort answer cache with explicit serialization."""

import sqlite3

from pydantic import TypeAdapter

from app.application.errors import CacheError, InfrastructureError
from app.application.models import Answer
from app.infrastructure.persistence.sqlite.database import Database

_codec = TypeAdapter(Answer)


class SQLiteAnswerCache:
    """Store only validated answers for a day."""

    def __init__(self, db: Database) -> None:
        """Bind the SQLite store used for optional validated answer caching."""
        self.db = db

    def get(self, key: str) -> Answer | None:
        """Load a retained record by its public identifier."""
        try:
            raw = self.get_cached(key)
            return _codec.validate_json(raw) if raw else None
        except (sqlite3.Error, InfrastructureError, ValueError) as error:
            raise CacheError from error

    def put(self, key: str, value: Answer) -> None:
        """Write a value to durable local storage."""
        try:
            self.cache(key, _codec.dump_json(value).decode())
        except (sqlite3.Error, InfrastructureError) as error:
            raise CacheError from error

    def get_cached(self, cache_key: str) -> str | None:
        """Fetch an unexpired serialized answer."""
        with self.db.connect() as db:
            row = db.execute(
                """SELECT payload
 FROM answers
 WHERE cache_key = ?
 AND ts >= datetime('now',
 '-1 day')""",
                (cache_key,),
            ).fetchone()
        return row["payload"] if row else None

    def cache(self, cache_key: str, payload: str) -> None:
        """Expire stale entries and atomically replace an answer."""
        with self.db.connect() as db:
            db.execute("DELETE FROM answers WHERE ts < datetime('now', '-1 day')")
            db.execute(
                """INSERT INTO answers (cache_key,
 payload) VALUES (?,
 ?)
                ON CONFLICT(cache_key) DO UPDATE SET payload = excluded.payload,
 ts = CURRENT_TIMESTAMP""",
                (cache_key, payload),
            )
