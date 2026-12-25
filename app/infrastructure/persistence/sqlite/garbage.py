"""Short SQL operations for durable offline erasure bookkeeping."""

from collections.abc import Sequence

from app.application.maintenance import RetiredArtifacts
from app.infrastructure.persistence.sqlite.database import Database


class SQLiteGarbageStore:
    """Keep retry state and reference checks independent of physical deletion."""

    def __init__(self, database: Database) -> None:
        """Bind erasure metadata to the same database as document references."""
        self.db = database

    def enqueue(self, digests: Sequence[str]) -> None:
        """Durably retain discovered canonical originals before inspecting references."""
        with self.db.transaction() as db:
            db.executemany(
                "INSERT OR IGNORE INTO garbage(digest) VALUES(?)", [(d,) for d in digests]
            )

    def artifacts(self) -> list[RetiredArtifacts]:
        """Materialize pending sources and close the connection before file operations."""
        with self.db.connect() as db:
            rows = db.execute("SELECT * FROM artifact_garbage").fetchall()
        return [RetiredArtifacts(**dict(row)) for row in rows]

    def digests(self) -> list[str]:
        """Materialize pending content identifiers before file operations."""
        with self.db.connect() as db:
            return [row[0] for row in db.execute("SELECT digest FROM garbage").fetchall()]

    def referenced(self, digest: str) -> bool:
        """Check both current records and historical revisions across all corpora."""
        with self.db.connect() as db:
            return (
                db.execute(
                    "SELECT 1 FROM documents WHERE content_hash=? "
                    "UNION ALL SELECT 1 FROM revisions WHERE content_hash=? LIMIT 1",
                    (digest, digest),
                ).fetchone()
                is not None
            )

    def acknowledge_artifact(self, item: RetiredArtifacts) -> None:
        """Complete one retired source only after its physical erasure succeeds."""
        with self.db.transaction() as db:
            db.execute(
                "DELETE FROM artifact_garbage WHERE corpus_id=? AND doc_id=?",
                (item.corpus_id, item.doc_id),
            )

    def acknowledge_digest(self, digest: str) -> None:
        """Forget completed content bookkeeping in an independent short transaction."""
        with self.db.transaction() as db:
            db.execute("DELETE FROM garbage WHERE digest=?", (digest,))
