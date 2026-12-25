"""Read the current catalog independently of writes."""

import json
import sqlite3

from app.infrastructure.persistence.sqlite.database import Database
from app.infrastructure.persistence.sqlite.knowledge import VISIBLE
from app.infrastructure.persistence.sqlite.revisions import key

DOCUMENT_FIELDS = """d.logical_id AS id,d.corpus_id,d.owner,d.title,
 d.doc_type,
 d.visibility,
 d.pages,
 d.ocr_used,
    d.status,
 d.doc_date,
 d.counterparty,
    (SELECT valid_from
 FROM revisions
 WHERE doc_id=d.id ORDER BY id DESC LIMIT 1) AS valid_from,
    (SELECT valid_to
 FROM revisions
 WHERE doc_id=d.id ORDER BY id DESC LIMIT 1) AS valid_to,
    (SELECT count(*)
 FROM chunks c
 WHERE c.doc_id=d.id
 AND c.revision=(SELECT max(id)
 FROM revisions
 WHERE doc_id=d.id)) AS chunks"""


def _public_document(row: sqlite3.Row) -> dict:
    """Decode stored visibility and OCR metadata for the public catalogue projection."""
    item = dict(row)
    item["visibility"] = json.loads(item["visibility"])
    item["ocr_used"] = bool(item["ocr_used"])
    return item


class Catalog:
    """Read catalog metadata without starting a write transaction."""

    def __init__(self, database: Database) -> None:
        """Bind the read-side database without opening a persistent connection."""
        self.db = database

    def list_documents(
        self,
        company: str | None,
        doc_type: str | None,
        q: str | None,
        limit: int,
        offset: int,
        corpus_id: str = "default",
    ) -> dict:
        """Filter and paginate a single corpus."""
        conditions = f"""WHERE d.corpus_id=:corpus AND d.deleted=0 AND {VISIBLE}
            AND (:doc_type IS NULL OR d.doc_type = :doc_type)"""
        filters = {"corpus": corpus_id, "company": company, "doc_type": doc_type}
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

    def get(self, doc_id: str, corpus_id: str = "default") -> dict | None:
        """Load a retained record by its public identifier."""
        with self.db.connect() as db:
            db.execute("BEGIN")
            row = db.execute(
                f"""SELECT {DOCUMENT_FIELDS} FROM documents d
                WHERE d.id = :id AND d.deleted=0 AND {VISIBLE}""",
                {"id": key(doc_id, corpus_id), "company": None},
            ).fetchone()
            if row is None:
                return None
            sections = db.execute(
                """SELECT DISTINCT section AS title,
 page
 FROM chunks

 WHERE revision=(SELECT max(id)
 FROM revisions
 WHERE doc_id=?)
 AND section IS NOT NULL ORDER BY page,
 ord""",
                (key(doc_id, corpus_id),),
            ).fetchall()
        return {**_public_document(row), "sections": [dict(row) for row in sections]}
