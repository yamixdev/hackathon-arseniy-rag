"""SQLite document lifecycle and publication adapter."""

import json
from pathlib import PurePosixPath

from app.application.jobs import Upload
from app.domain.access import restrict
from app.infrastructure.index_models import IndexedChunk, IndexedDocument
from app.infrastructure.persistence.sqlite.catalog import Catalog
from app.infrastructure.persistence.sqlite.database import Database
from app.infrastructure.persistence.sqlite.publication import SQLiteCorpusPublication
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

    def purge_record(self, doc_id: str, corpus_id: str = "default") -> bool:
        """Erase a hidden record and enqueue cleanup; physical erasure is a separate scenario."""
        return self._change(doc_id, corpus_id, "purge")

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
        """Retain the legacy write entry while delegating the complete publication unit."""
        return SQLiteCorpusPublication(self.db).import_documents(
            documents,
            if_empty=if_empty,
            source_root=source_root,
            snapshot_path=snapshot_path,
            corpus_id=corpus_id,
        )

    def active_snapshot(self, corpus_id: str = "default") -> str | None:
        """Delegate the legacy publication-pointer read to the corpus adapter."""
        return SQLiteCorpusPublication(self.db).active_snapshot(corpus_id)
