"""Atomic corpus publication and revision repositories on one SQL connection."""

import json
import sqlite3
from collections.abc import Generator
from contextlib import contextmanager

from app.application.documents import Publication, publish_batch
from app.application.ingestion import PreparedCorpus
from app.infrastructure.index_models import IndexedDocument
from app.infrastructure.persistence.sqlite.database import Database
from app.infrastructure.persistence.sqlite.revisions import key, publish


class SQLiteCorpusPublication:
    """Publish a whole corpus and its immutable artifact pointer in one transaction."""

    def __init__(
        self, database: Database, corpus_id: str = "default", source_root: str | None = None
    ) -> None:
        """Bind publication storage and optional folder scope for prepared imports."""
        self.db, self.corpus_id, self.source_root = database, corpus_id, source_root

    def publish(self, prepared: PreparedCorpus[IndexedDocument]) -> int:
        """Initialize storage and publish a complete prepared corpus atomically."""
        self.db.initialize()
        return self.import_documents(
            list(prepared.documents),
            if_empty=False,
            source_root=self.source_root,
            snapshot_path=prepared.snapshot,
            corpus_id=self.corpus_id,
        )

    def import_documents(
        self,
        documents: list[IndexedDocument],
        *,
        if_empty: bool,
        source_root: str | None = None,
        snapshot_path: str | None = None,
        corpus_id: str = "default",
    ) -> int:
        """Apply an entire prepared index through a single unit of work."""

        @contextmanager
        def unit() -> Generator[Publication[IndexedDocument]]:
            """Keep all repositories on the same connection until commit."""
            with self.db.transaction() as db:
                yield SQLitePublication(db, corpus_id, source_root)
                if snapshot_path is not None:
                    db.execute(
                        "INSERT INTO corpus_publications(corpus_id,snapshot_path) VALUES(?,?) "
                        "ON CONFLICT(corpus_id) DO UPDATE SET snapshot_path=excluded.snapshot_path,"
                        "created_at=CURRENT_TIMESTAMP",
                        (corpus_id, snapshot_path),
                    )

        return publish_batch(
            documents, unit, corpus_id=corpus_id, if_empty=if_empty, mirror=source_root is not None
        )

    def active_snapshot(self, corpus_id: str = "default") -> str | None:
        """Read the immutable file set committed with this corpus."""
        with self.db.connect() as db:
            row = db.execute(
                "SELECT snapshot_path FROM corpus_publications WHERE corpus_id=?", (corpus_id,)
            ).fetchone()
        return row[0] if row else None


class SQLitePublication:
    """All writes on the same connection. No I/O outside the database."""

    def __init__(self, db: sqlite3.Connection, corpus_id: str, source_root: str | None) -> None:
        """Bind one transaction, corpus and optional mirrored source directory."""
        self.db = db
        self.corpus_id = corpus_id
        self.source_root = source_root

    def populated(self) -> bool:
        """Check whether this corpus already contains documents."""
        return bool(
            self.db.execute(
                "SELECT 1 FROM documents WHERE corpus_id=? LIMIT 1", (self.corpus_id,)
            ).fetchone()
        )

    def upsert(self, document: IndexedDocument) -> None:
        """Update access metadata and append changed content."""
        identity = key(document.id, self.corpus_id)
        self._upsert(self.db, identity, self.corpus_id, document)
        publish(self.db, identity, document)
        if self.source_root is not None:
            self.db.execute(
                """INSERT INTO corpus_documents (doc_id,source_root) VALUES (?,?)
            ON CONFLICT(doc_id) DO UPDATE SET source_root=excluded.source_root""",
                (identity, self.source_root),
            )
        else:
            self.db.execute("DELETE FROM corpus_documents WHERE doc_id=?", (identity,))

    def retire_missing(self, active: set[str]) -> None:
        """Mirror one folder per corpus. Its absolute path is diagnostic only."""
        rows = self.db.execute(
            """SELECT doc_id,logical_id FROM corpus_documents JOIN documents ON documents.id=doc_id
                WHERE corpus_id=? AND deleted=0""",
            (self.corpus_id,),
        ).fetchall()
        for row in rows:
            if row["logical_id"] not in active:
                self.db.execute("UPDATE documents SET deleted=2 WHERE id=?", (row[0],))
                self.db.execute(
                    "INSERT INTO document_events(doc_id,action) VALUES(?,'missing')", (row[0],)
                )

    @staticmethod
    def _upsert(
        db: sqlite3.Connection, document: str, corpus_id: str, doc: IndexedDocument
    ) -> None:
        """Update document metadata without reviving an explicitly manually deleted source."""
        db.execute(
            """INSERT INTO documents(id,
 logical_id,
 corpus_id,
 title,
 source_path,
 doc_type,
 visibility,
 pages,
 ocr_used,
 doc_date,
 counterparty,
 owner,
 content_hash)
        VALUES(?,
 ?,
 ?,
 ?,
 ?,
 ?,
 ?,
 ?,
 ?,
 ?,
 ?,
 ?,
 ?)
        ON CONFLICT(id) DO UPDATE SET title=excluded.title,
 source_path=excluded.source_path,

        doc_type=excluded.doc_type,
 visibility=excluded.visibility,
 pages=excluded.pages,

        ocr_used=excluded.ocr_used,
 doc_date=excluded.doc_date,
 counterparty=excluded.counterparty,

        owner=excluded.owner,
 content_hash=excluded.content_hash,
 status='indexed',

        deleted=CASE WHEN documents.deleted=2 THEN 0 ELSE documents.deleted END,

        created_at=CURRENT_TIMESTAMP""",
            (
                document,
                doc.id,
                corpus_id,
                doc.title,
                doc.source_path,
                doc.doc_type,
                json.dumps(doc.visibility),
                doc.pages,
                doc.ocr_used,
                doc.doc_date,
                doc.counterparty,
                doc.owner,
                doc.content_hash,
            ),
        )
