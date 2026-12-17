import json
import re
import sqlite3
from pathlib import PurePosixPath

from app.db.catalog import Catalog
from app.db.revisions import key, publish
from app.schemas.documents import IndexedChunk, IndexedDocument


class Documents(Catalog):
    """Write side for a versioned collection."""

    def _change(self, doc_id: str, corpus_id: str, action: str) -> bool:
        statements = {
            "delete": "UPDATE documents SET deleted=1 WHERE id=? AND deleted=0",
            "restore": "UPDATE documents SET deleted=0 WHERE id=? AND deleted=1",
            "purge": "DELETE FROM documents WHERE id=? AND deleted=1",
        }
        document = key(doc_id, corpus_id)
        with self.db.transaction() as db:
            if not db.execute(statements[action], (document,)).rowcount:
                return False
            db.execute("INSERT INTO document_events(doc_id,action) VALUES(?,?)", (document, action))
            db.execute("DELETE FROM answers")
            return True

    def delete(self, doc_id: str, corpus_id: str = "default") -> bool:
        return self._change(doc_id, corpus_id, "delete")

    def restore(self, doc_id: str, corpus_id: str = "default") -> bool:
        return self._change(doc_id, corpus_id, "restore")

    def purge(self, doc_id: str, corpus_id: str = "default") -> bool:
        return self._change(doc_id, corpus_id, "purge")

    def queue_upload(
        self, doc_id: str, filename: str, visibility: list[str], corpus_id: str = "default"
    ) -> None:
        with self.db.connect() as db:
            db.execute(
                """INSERT INTO documents (id,logical_id,corpus_id,title, source_path, doc_type, visibility, status)
                VALUES (?, ?, ?, ?, ?, 'other', ?, 'indexing')""",
                (
                    key(doc_id, corpus_id),
                    doc_id,
                    corpus_id,
                    PurePosixPath(filename).stem,
                    filename,
                    json.dumps(visibility),
                ),
            )

    def finish_upload(
        self, doc_id: str, chunks: list[IndexedChunk], pages: int | None, corpus_id: str = "default"
    ) -> None:
        with self.db.connect() as db:
            changed = db.execute(
                """UPDATE documents SET status = 'indexed', pages = ?, created_at = CURRENT_TIMESTAMP
                WHERE id = ? AND status = 'indexing'""",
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
                )
                publish(db, key(doc_id, corpus_id), doc)

    def fail_upload(self, doc_id: str, corpus_id: str = "default") -> None:
        with self.db.connect() as db:
            db.execute(
                "UPDATE documents SET status = 'error' WHERE id = ? AND status = 'indexing'",
                (key(doc_id, corpus_id),),
            )

    def import_documents(
        self,
        documents: list[IndexedDocument],
        *,
        if_empty: bool,
        source_root: str | None = None,
        corpus_id: str = "default",
    ) -> int:
        active = {key(doc.id, corpus_id) for doc in documents}
        if len(active) != len(documents):
            raise ValueError("Duplicate document ID in batch")
        with self.db.transaction() as db:
            if (
                if_empty
                and db.execute(
                    "SELECT 1 FROM documents WHERE corpus_id=? LIMIT 1", (corpus_id,)
                ).fetchone()
            ):
                return 0
            for doc in documents:
                document = key(doc.id, corpus_id)
                self._upsert(db, document, corpus_id, doc)
                publish(db, document, doc)
                if source_root is not None:
                    db.execute(
                        """INSERT INTO corpus_documents (doc_id,source_root) VALUES (?,?)
                        ON CONFLICT(doc_id) DO UPDATE SET source_root=excluded.source_root""",
                        (document, source_root),
                    )
            if source_root is not None:
                rows = db.execute(
                    """SELECT doc_id FROM corpus_documents JOIN documents ON documents.id=doc_id
                WHERE corpus_id=? AND source_root=? AND deleted=0""",
                    (corpus_id, source_root),
                ).fetchall()
                for row in rows:
                    if row[0] not in active:
                        db.execute("UPDATE documents SET deleted=1 WHERE id=?", (row[0],))
                        db.execute(
                            "INSERT INTO document_events(doc_id,action) VALUES(?,'missing')",
                            (row[0],),
                        )
        return len(documents)

    @staticmethod
    def _upsert(
        db: sqlite3.Connection, document: str, corpus_id: str, doc: IndexedDocument
    ) -> None:
        db.execute(
            """INSERT INTO documents(id,logical_id,corpus_id,title,source_path,doc_type,visibility,pages,ocr_used,doc_date,counterparty,owner,content_hash)
        VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)
        ON CONFLICT(id) DO UPDATE SET title=excluded.title,source_path=excluded.source_path,
        doc_type=excluded.doc_type,visibility=excluded.visibility,pages=excluded.pages,
        ocr_used=excluded.ocr_used,doc_date=excluded.doc_date,counterparty=excluded.counterparty,
        owner=excluded.owner,content_hash=excluded.content_hash,status='indexed',
        deleted=CASE WHEN (SELECT action FROM document_events WHERE doc_id=excluded.id ORDER BY rowid DESC LIMIT 1)='missing' THEN 0 ELSE deleted END,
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

    def rebuild_search(self) -> None:
        with self.db.connect() as db:
            db.execute("INSERT INTO chunks_fts (chunks_fts) VALUES ('rebuild')")


HEADING = re.compile(r"^\s{0,3}#{1,6}\s+(.+?)\s*#*\s*$")


def text_chunks(text: str, page: int | None = None) -> list[IndexedChunk]:
    chunks = []

    def append_section(lines: list[str], title: str | None) -> None:
        words = " ".join(lines).split()
        for start in range(0, len(words), 250):
            chunks.append(
                IndexedChunk(text=" ".join(words[start : start + 280]), section=title, page=page)
            )
            if start + 280 >= len(words):
                break

    section = None
    lines = []
    for line in text.splitlines():
        heading = HEADING.match(line)
        if heading:
            append_section(lines, section)
            section = heading[1][:500]
            lines = []
        else:
            lines.append(line)
    append_section(lines, section)
    return chunks
