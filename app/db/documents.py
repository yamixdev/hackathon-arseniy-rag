import json
import re
import sqlite3
from pathlib import PurePosixPath

from app.db.database import Database
from app.db.knowledge import VISIBLE, terms
from app.schemas.documents import IndexedChunk, IndexedDocument

DOCUMENT_FIELDS = """d.id, d.title, d.doc_type, d.visibility, d.pages, d.ocr_used,
    d.status, d.doc_date, d.counterparty,
    (SELECT count(*) FROM chunks c WHERE c.doc_id = d.id) AS chunks"""
HEADING = re.compile(r"^\s{0,3}#{1,6}\s+(.+?)\s*#*\s*$")


def _public_document(row: sqlite3.Row) -> dict:
    item = dict(row)
    item["visibility"] = json.loads(item["visibility"])
    item["ocr_used"] = bool(item["ocr_used"])
    return item


def _insert_chunks(db: sqlite3.Connection, doc_id: str, chunks: list[IndexedChunk]) -> None:
    for position, chunk in enumerate(chunks):
        body_terms = terms(chunk.text)
        db.execute(
            """INSERT INTO chunks (doc_id, ord, page, section, text, tokens, section_tokens, token_count)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                doc_id,
                position,
                chunk.page,
                chunk.section,
                chunk.text,
                " ".join(body_terms),
                " ".join(terms(chunk.section or "")),
                len(body_terms),
            ),
        )


class Documents:
    def __init__(self, database: Database) -> None:
        self.db = database

    def list_documents(
        self, company: str | None, doc_type: str | None, q: str | None, limit: int, offset: int
    ) -> dict:
        conditions = f"""WHERE {VISIBLE} AND (:doc_type IS NULL OR d.doc_type = :doc_type)"""
        filters = {"company": company, "doc_type": doc_type}
        with self.db.connect() as db:
            if q:
                # SQLite's default case-insensitive LIKE only handles ASCII.
                db.create_function("contains_text", 2, lambda text, query: query in text.casefold())
                conditions += " AND contains_text(d.title, :q)"
                filters["q"] = q.casefold()
            db.execute("BEGIN")
            row = db.execute(f"SELECT count(*) FROM documents d {conditions}", filters).fetchone()
            rows = db.execute(
                f"""SELECT {DOCUMENT_FIELDS} FROM documents d {conditions}
                ORDER BY d.title, d.id LIMIT :limit OFFSET :offset""",
                {**filters, "limit": limit, "offset": offset},
            ).fetchall()
        return {"items": [_public_document(row) for row in rows], "total": row[0]}

    def get(self, doc_id: str) -> dict | None:
        with self.db.connect() as db:
            db.execute("BEGIN")
            row = db.execute(
                f"SELECT {DOCUMENT_FIELDS} FROM documents d WHERE d.id = ?", (doc_id,)
            ).fetchone()
            if row is None:
                return None
            sections = db.execute(
                """SELECT DISTINCT section AS title, page FROM chunks
                WHERE doc_id = ? AND section IS NOT NULL ORDER BY page, ord""",
                (doc_id,),
            ).fetchall()
        return {**_public_document(row), "sections": [dict(row) for row in sections]}

    def delete(self, doc_id: str) -> bool:
        with self.db.connect() as db:
            return db.execute("DELETE FROM documents WHERE id = ?", (doc_id,)).rowcount > 0

    def queue_upload(self, doc_id: str, filename: str, visibility: list[str]) -> None:
        with self.db.connect() as db:
            db.execute(
                """INSERT INTO documents (id, title, source_path, doc_type, visibility, status)
                VALUES (?, ?, ?, 'other', ?, 'indexing')""",
                (doc_id, PurePosixPath(filename).stem, filename, json.dumps(visibility)),
            )

    def finish_upload(self, doc_id: str, chunks: list[IndexedChunk], pages: int | None) -> None:
        with self.db.connect() as db:
            changed = db.execute(
                """UPDATE documents SET status = 'indexed', pages = ?, created_at = CURRENT_TIMESTAMP
                WHERE id = ? AND status = 'indexing'""",
                (pages, doc_id),
            ).rowcount
            if changed:
                _insert_chunks(db, doc_id, chunks)

    def fail_upload(self, doc_id: str) -> None:
        with self.db.connect() as db:
            db.execute(
                "UPDATE documents SET status = 'error' WHERE id = ? AND status = 'indexing'",
                (doc_id,),
            )

    def import_documents(
        self,
        documents: list[IndexedDocument],
        *,
        if_empty: bool,
        source_root: str | None = None,
    ) -> int:
        with self.db.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            if if_empty and db.execute("SELECT 1 FROM documents LIMIT 1").fetchone():
                return 0
            for doc in documents:
                db.execute(
                    """INSERT INTO documents
                    (id, title, source_path, doc_type, visibility, pages, ocr_used, doc_date, counterparty)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(id) DO UPDATE SET title=excluded.title,
                        source_path=excluded.source_path, doc_type=excluded.doc_type,
                        visibility=excluded.visibility, pages=excluded.pages, ocr_used=excluded.ocr_used,
                        doc_date=excluded.doc_date, counterparty=excluded.counterparty, status='indexed',
                        created_at=CURRENT_TIMESTAMP""",
                    (
                        doc.id,
                        doc.title,
                        doc.source_path,
                        doc.doc_type,
                        json.dumps(doc.visibility),
                        doc.pages,
                        doc.ocr_used,
                        doc.doc_date,
                        doc.counterparty,
                    ),
                )
                db.execute("DELETE FROM chunks WHERE doc_id = ?", (doc.id,))
                _insert_chunks(db, doc.id, doc.chunks)
                if source_root is None:
                    db.execute("DELETE FROM corpus_documents WHERE doc_id = ?", (doc.id,))
                else:
                    db.execute(
                        """INSERT INTO corpus_documents (doc_id, source_root) VALUES (?, ?)
                        ON CONFLICT(doc_id) DO UPDATE SET source_root=excluded.source_root""",
                        (doc.id, source_root),
                    )
            if source_root is not None:
                active = {doc.id for doc in documents}
                previous = db.execute(
                    "SELECT doc_id FROM corpus_documents WHERE source_root = ?", (source_root,)
                ).fetchall()
                db.executemany(
                    "DELETE FROM documents WHERE id = ?",
                    (row for row in previous if row["doc_id"] not in active),
                )
        return len(documents)

    def rebuild_search(self) -> None:
        with self.db.connect() as db:
            db.execute("INSERT INTO chunks_fts (chunks_fts) VALUES ('rebuild')")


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
