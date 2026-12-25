"""SQLite document lifecycle and publication adapter."""

import json
import sqlite3
from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path, PurePosixPath

from app.application.documents import Publication, publish_batch
from app.application.jobs import Upload
from app.domain.access import restrict
from app.infrastructure.index_models import IndexedChunk, IndexedDocument
from app.infrastructure.persistence.sqlite.catalog import Catalog
from app.infrastructure.persistence.sqlite.database import Database
from app.infrastructure.persistence.sqlite.revisions import key, publish


class Documents:
    """Write-side adapter with legacy catalog methods for existing CLI consumers."""

    def __init__(self, database: Database) -> None:
        """Bind document writes and their compatible read-side adapter entry points."""
        self.db = database

    def get(self, doc_id: str, corpus_id: str = "default") -> dict | None:
        """Retain the old repository entry while delegating reads to the query adapter."""
        return Catalog(self.db).get(doc_id, corpus_id)

    def list_documents(
        self,
        company: str | None,
        doc_type: str | None,
        q: str | None,
        limit: int,
        offset: int,
        corpus_id: str = "default",
    ) -> dict:
        """Retain CLI compatibility without inheriting the read model."""
        return Catalog(self.db).list_documents(company, doc_type, q, limit, offset, corpus_id)

    def _change(self, doc_id: str, corpus_id: str, action: str) -> bool:
        """Apply a lifecycle transition, invalidate answers and queue unreferenced artifacts."""
        statements = {
            "delete": "UPDATE documents SET deleted=1 WHERE id=? AND deleted=0",
            "restore": "UPDATE documents SET deleted=0 WHERE id=? AND deleted<>0",
            "purge": "DELETE FROM documents WHERE id=? AND deleted<>0",
        }
        document = key(doc_id, corpus_id)
        with self.db.transaction() as db:
            if action == "purge":
                db.execute(
                    "INSERT OR REPLACE INTO artifact_garbage "
                    "SELECT d.corpus_id,d.logical_id,d.source_path,p.snapshot_path "
                    "FROM documents d JOIN corpus_publications p ON p.corpus_id=d.corpus_id "
                    "WHERE d.id=? AND d.deleted<>0",
                    (document,),
                )
                db.execute(
                    """INSERT OR IGNORE INTO garbage SELECT content_hash
 FROM revisions

 WHERE doc_id=?
 AND content_hash IS NOT NULL
 AND EXISTS(
                    SELECT 1
 FROM documents
 WHERE id=?
 AND deleted<>0)
                    UNION SELECT content_hash
 FROM documents
 WHERE id=?
 AND deleted<>0
 AND content_hash IS NOT NULL""",
                    (document, document, document),
                )
            if not db.execute(statements[action], (document,)).rowcount:
                return False
            db.execute("INSERT INTO document_events(doc_id,action) VALUES(?,?)", (document, action))
            if action == "purge":
                db.execute(
                    """DELETE
 FROM jobs
 WHERE id=?
 AND kind='upload'
 AND json_extract(payload,'$.corpus_id')=?""",
                    (doc_id, corpus_id),
                )
            db.execute("DELETE FROM answers")
            return True

    def delete(self, doc_id: str, corpus_id: str = "default") -> bool:
        """Hide a document and its revisions from search."""
        return self._change(doc_id, corpus_id, "delete")

    def restore(self, doc_id: str, corpus_id: str = "default") -> bool:
        """Make a soft-deleted document visible again."""
        return self._change(doc_id, corpus_id, "restore")

    def purge(self, doc_id: str, corpus_id: str = "default") -> bool:
        """Permanently remove a deleted document and collect unused originals offline."""
        changed = self._change(doc_id, corpus_id, "purge")
        self.collect()
        return changed

    def collect(self) -> None:
        """Retry offline blob removal only after the last reference is gone."""
        from app.infrastructure.storage.originals import Originals

        originals = Originals(self.db.path)
        from app.infrastructure.storage.snapshots import Snapshots

        with self.db.transaction() as db:
            for path in originals.root.glob("*"):
                if path.is_file() and len(path.name) == 64:
                    try:
                        originals.path(path.name)
                    except ValueError:
                        continue
                    db.execute("INSERT OR IGNORE INTO garbage(digest) VALUES(?)", (path.name,))
            artifacts = db.execute("SELECT * FROM artifact_garbage").fetchall()
            for item in artifacts:
                snapshot = Path(item["snapshot_path"])
                Snapshots(snapshot.parent.parent).purge_document(
                    item["doc_id"], item["source_path"]
                )
                db.execute(
                    "DELETE FROM artifact_garbage WHERE corpus_id=? AND doc_id=?",
                    (item["corpus_id"], item["doc_id"]),
                )
            for row in db.execute("SELECT digest FROM garbage").fetchall():
                digest = row[0]
                referenced = db.execute(
                    """SELECT 1
 FROM documents
 WHERE content_hash=?
                  UNION ALL SELECT 1
 FROM revisions
 WHERE content_hash=? LIMIT 1""",
                    (digest, digest),
                ).fetchone()
                if not referenced:
                    originals.path(digest).unlink(missing_ok=True)
                    from app.infrastructure.cache.uploads import UploadedContentCache

                    UploadedContentCache(self.db.path).remove(digest)
                    for item in artifacts:
                        snapshot = Path(item["snapshot_path"])
                        Snapshots(snapshot.parent.parent).purge_cache(digest)
                db.execute("DELETE FROM garbage WHERE digest=?", (digest,))

    def queue_upload(self, upload: Upload) -> None:
        """Record a placeholder and a pending task together."""
        doc_id, filename, corpus_id, digest = (
            upload.id,
            upload.filename,
            upload.corpus_id,
            upload.digest,
        )
        with self.db.transaction() as db:
            db.execute(
                """INSERT INTO documents(id,
 logical_id,
 corpus_id,
 title,
 source_path,
 doc_type,
 visibility,
 status,
 content_hash,
 owner)
                VALUES(?,
 ?,
 ?,
 ?,
 ?,
 'other',
 ?,
 'indexing',
 ?,
 ?)""",
                (
                    key(doc_id, corpus_id),
                    doc_id,
                    corpus_id,
                    PurePosixPath(filename).stem,
                    filename,
                    json.dumps(upload.visibility),
                    digest,
                    upload.owner,
                ),
            )
            payload = {"filename": filename, "digest": digest, "corpus_id": corpus_id}
            db.execute(
                "INSERT INTO jobs(id,kind,payload,state) VALUES(?,'upload',?,'pending')",
                (doc_id, json.dumps(payload)),
            )

    def finish_upload(
        self, doc_id: str, chunks: list[IndexedChunk], pages: int | None, corpus_id: str = "default"
    ) -> None:
        """Publish only when the upload still awaits indexing."""
        with self.db.connect() as db:
            changed = db.execute(
                """UPDATE documents SET status = 'indexed',
 pages = ?,
 created_at = CURRENT_TIMESTAMP

 WHERE id = ?
 AND status = 'indexing'""",
                (pages, key(doc_id, corpus_id)),
            ).rowcount
            if changed:
                row = db.execute(
                    "SELECT * FROM documents WHERE id=?", (key(doc_id, corpus_id),)
                ).fetchone()
                doc = IndexedDocument(
                    id=doc_id,
                    title=row["title"],
                    source_path=row["source_path"],
                    visibility=json.loads(row["visibility"]),
                    pages=pages,
                    chunks=chunks,
                    content_hash=row["content_hash"],
                    owner=row["owner"],
                )
                publish(db, key(doc_id, corpus_id), doc)

    def restrict_access(self, corpus_id: str, entries: list[dict]) -> None:
        """Narrow reviewed scopes even when a sibling cannot be parsed."""
        with self.db.transaction() as db:
            for entry in entries:
                if not entry.get("visibility") or not entry.get("id"):
                    continue
                identity = key(entry["id"], corpus_id)
                row = db.execute(
                    "SELECT visibility FROM documents WHERE id=?", (identity,)
                ).fetchone()
                if not row:
                    continue
                previous = json.loads(row[0])
                narrowed = restrict(previous, entry["visibility"])
                if set(narrowed) != set(previous):
                    db.execute(
                        "UPDATE documents SET visibility=? WHERE id=?",
                        (json.dumps(narrowed), identity),
                    )
                    db.execute(
                        "INSERT INTO document_events(doc_id,action) VALUES(?,'restrict')",
                        (identity,),
                    )
                    db.execute("DELETE FROM answers")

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

    def rebuild_search(self) -> None:
        """Regenerate the FTS5 index from stored chunks."""
        with self.db.connect() as db:
            db.execute("INSERT INTO chunks_fts (chunks_fts) VALUES ('rebuild')")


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
