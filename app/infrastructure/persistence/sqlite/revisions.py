"""Versioned publication primitives. Caller owns the transaction."""

import hashlib
import re
import sqlite3
from datetime import date

from app.domain.documents import Period, corpus
from app.infrastructure.index_models import IndexedChunk, IndexedDocument
from app.infrastructure.persistence.sqlite.knowledge import terms


def key(doc_id: str, corpus_id: str) -> str:
    """Keep external document IDs local to a single corpus."""
    return f"{corpus(corpus_id)}:{doc_id}"


def publish(db: sqlite3.Connection, doc_id: str, doc: IndexedDocument) -> None:
    """Idempotent ingestion. Metadata-only access changes keep their history."""
    content = doc.model_dump_json(exclude={"owner", "visibility"})
    fingerprint = hashlib.sha256(content.encode()).hexdigest()
    previous = db.execute(
        "SELECT fingerprint FROM revisions WHERE doc_id=? ORDER BY id DESC LIMIT 1", (doc_id,)
    ).fetchone()
    if previous and previous[0] == fingerprint:
        return
    period = Period(doc.valid_from or (date.today() if previous else date.min), doc.valid_to)
    revision = db.execute(
        """INSERT INTO revisions(doc_id,title,doc_type,fingerprint,valid_from,valid_to,content_hash)
        VALUES(?,?,?,?,?,?,?) RETURNING id""",
        (
            doc_id,
            doc.title,
            doc.doc_type,
            fingerprint,
            period.start.isoformat(),
            period.end.isoformat() if period.end else None,
            doc.content_hash,
        ),
    ).fetchone()[0]
    _insert_chunks(db, doc_id, revision, doc.chunks)
    db.execute("INSERT INTO document_events(doc_id,action) VALUES (?, 'publish')", (doc_id,))


def _insert_chunks(
    db: sqlite3.Connection, doc_id: str, revision: int, chunks: list[IndexedChunk]
) -> None:
    """Insert revision-local chunks and resolve context links only within that revision."""
    identifiers = []
    for position, chunk in enumerate(chunks):
        body_terms = terms(chunk.text)
        cursor = db.execute(
            """INSERT INTO chunks (doc_id,
 revision,locator,ord,
 page,
 section,
 text,
 tokens,
 section_tokens,
 token_count)
            VALUES (?,
 ?,
 ?,
 ?,
 ?,
 ?,
 ?,
 ?,
 ?,
 ?)""",
            (
                doc_id,
                revision,
                chunk.locator,
                position,
                chunk.page,
                chunk.section,
                chunk.text,
                " ".join(body_terms),
                " ".join(terms(chunk.section or "")),
                len(body_terms),
            ),
        )
        identifiers.append(cursor.lastrowid)
    references = {}
    for identity, chunk in zip(identifiers, chunks, strict=True):
        for reference in re.findall(r"#/(?:texts|tables)/\d+", chunk.locator or ""):
            references.setdefault(reference, identity)
    for identity, chunk in zip(identifiers, chunks, strict=True):
        targets = {references[ref] for ref in chunk.context_refs if ref in references}
        db.executemany(
            "INSERT OR IGNORE INTO chunk_context(chunk_id,context_id) VALUES(?,?)",
            [(identity, target) for target in targets if target != identity],
        )
