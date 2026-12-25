"""FTS5 matching, visibility filtering and index diagnostics."""

import json
import re
import sqlite3
from dataclasses import replace
from datetime import date

import snowballstemmer

from app.application.ports import IndexStats
from app.domain.access import COMPANIES, COMPANY_IDS, SearchScope
from app.domain.evidence import Fragment
from app.infrastructure.persistence.sqlite.database import Database
from app.infrastructure.retrieval.vocabulary import alternatives, canonical

WORDS = re.compile(r"[a-zа-я0-9]+")
STOP_WORDS = frozenset(
    [
        "а",
        "без",
        "в",
        "во",
        "где",
        "да",
        "для",
        "до",
        "его",
        "ее",
        "если",
        "за",
        "и",
        "из",
        "или",
        "как",
        "какая",
        "какие",
        "каких",
        "какой",
        "какое",
        "каком",
        "какова",
        "каков",
        "каковы",
        "чем",
        "чему",
        "когда",
        "кто",
        "ли",
        "мне",
        "можно",
        "мы",
        "на",
        "надо",
        "не",
        "но",
        "о",
        "об",
        "он",
        "она",
        "они",
        "от",
        "по",
        "под",
        "при",
        "про",
        "с",
        "со",
        "скажи",
        "сколько",
        "так",
        "там",
        "у",
        "то",
        "тут",
        "уже",
        "что",
        "чтобы",
        "это",
        "этот",
        "этого",
        "этой",
        "этом",
        "эти",
        "этих",
        "указан",
        "указана",
        "указаны",
        "указано",
        "я",
        "вы",
    ]
)
FOLLOW_UP = re.compile(
    r"\b(он|она|оно|они|его|ее|их|него|нее|ним|них|ней|этот|этого|этой|эти|этих|там)\b"
)


def words(text: str) -> list[str]:
    """Normalize case and extract searchable alphanumeric tokens."""
    return WORDS.findall(text.casefold().replace("ё", "е"))


def terms(text: str) -> list[str]:
    """Remove stop words and stem Russian terms."""
    significant = (word for word in words(text) if word not in STOP_WORDS)
    stemmer = snowballstemmer.stemmer("russian")
    return [
        canonical(stemmer.stemWord(word)) if "а" <= word[0] <= "я" else word for word in significant
    ]


COMPANY_SQL = ", ".join(f"'{company}'" for company in (*sorted(COMPANY_IDS), "shared"))
VISIBLE = f"""EXISTS (

        SELECT 1 FROM json_each(d.visibility) AS v
        WHERE v.value IN ({COMPANY_SQL}) AND (:company IS NULL OR v.value IN ('shared', :company))
)"""


DEFAULT_SCOPE = SearchScope()

_EFFECTIVE = """
    d.deleted=0 AND d.corpus_id=:corpus AND d.status='indexed'
    AND json_array_length(d.visibility)>0
    AND r.id=(SELECT id FROM revisions WHERE doc_id=d.id AND valid_from<=:day
        ORDER BY valid_from DESC,id DESC LIMIT 1)
    AND (r.valid_to IS NULL OR :day<r.valid_to)
"""


class Knowledge:
    """Read scoped FTS5 candidates and corpus diagnostics."""

    def __init__(self, database: Database) -> None:
        """Bind scoped retrieval and readiness queries to a database adapter."""
        self.db = database

    def stats(self, corpus_id: str = "default", *, as_of: date | None = None) -> IndexStats:
        """Distinguish current availability from the total stored index size."""
        with self.db.connect() as db:
            row = db.execute(
                f"""SELECT count(DISTINCT d.id) AS documents,count(c.id) AS chunks,
                (SELECT count(*) FROM chunks sc JOIN documents sd ON sd.id=sc.doc_id
                  WHERE sd.corpus_id=:corpus AND sd.status='indexed'
                  AND sd.deleted=0) AS stored_chunks,
                max(r.created_at) AS indexed_at FROM documents d JOIN revisions r ON r.doc_id=d.id
                JOIN chunks c ON c.revision=r.id WHERE {_EFFECTIVE}""",
                {"corpus": corpus_id, "day": (as_of or date.today()).isoformat()},
            ).fetchone()
        stats: IndexStats = {
            "documents": row["documents"],
            "chunks": row["chunks"],
            "stored_chunks": row["stored_chunks"],
            "indexed_at": row["indexed_at"],
        }
        if stats["indexed_at"]:
            stats["indexed_at"] = stats["indexed_at"].replace(" ", "T") + "Z"
        return stats

    def companies(self, corpus_id: str = "default") -> list[dict]:
        """List the configured companies and document counts."""
        with self.db.connect() as db:
            counts = dict(
                db.execute(
                    f"""SELECT v.value, count(DISTINCT d.id)
                    FROM documents d JOIN revisions r ON r.doc_id=d.id, json_each(d.visibility) v
                    WHERE {_EFFECTIVE} GROUP BY v.value""",
                    {"corpus": corpus_id, "day": date.today().isoformat()},
                ).fetchall()
            )
        return [
            {"id": company_id, "name": name, "kind": kind, "documents": counts.get(company_id, 0)}
            for company_id, name, kind in COMPANIES
        ]

    def search(
        self,
        query: str,
        company: str | None = None,
        k: int = 8,
        *,
        scope: SearchScope = DEFAULT_SCOPE,
        as_of: date | None = None,
    ) -> list[Fragment]:
        """Retrieve ranked candidates within the requested scope and date."""
        scope = scope.narrow(company)
        permissions = set(scope.allowed)
        if scope.include_shared:
            permissions.add("shared")
        query_terms = set(terms(query))
        if not query_terms:
            return []
        with self.db.connect() as db:
            rows = db.execute(
                f"""SELECT c.id, d.logical_id AS doc_id,r.title,r.doc_type,d.visibility,d.owner,
                    c.revision,c.locator,
                    c.page, c.section, c.text, c.tokens, c.section_tokens,
                    -bm25(chunks_fts, 1.0, 0.4) AS score
                    FROM chunks_fts JOIN chunks c ON c.id = chunks_fts.rowid
                    JOIN documents d ON d.id = c.doc_id
                    JOIN revisions r ON r.id=c.revision
                    WHERE chunks_fts MATCH :expression AND d.status='indexed' AND d.deleted=0
                    AND d.corpus_id=:corpus AND {VISIBLE}
                    AND EXISTS (SELECT 1 FROM json_each(d.visibility) v
                        JOIN json_each(:permissions) p ON p.value=v.value)
                    AND r.id=(SELECT id FROM revisions WHERE doc_id=d.id AND valid_from<=:day
                        ORDER BY valid_from DESC,id DESC LIMIT 1)
                    AND (r.valid_to IS NULL OR :day<r.valid_to)
                    ORDER BY score DESC, c.id
                    LIMIT :limit""",
                {
                    "corpus": scope.corpus_id,
                    "permissions": json.dumps(sorted(permissions)),
                    "day": (as_of or date.today()).isoformat(),
                    "expression": " OR ".join(
                        f'"{term}"' for term in sorted(alternatives(query_terms))
                    ),
                    "company": company,
                    # Bound duplicate-heavy scans without fetching the entire result set.
                    "limit": max(50, 10 * k),
                },
            )
            hits = self._distinct_hits(rows, k, company, permissions, query_terms)
            return self._with_context(db, hits)

    @staticmethod
    def _with_context(db: sqlite3.Connection, hits: list[Fragment]) -> list[Fragment]:
        """Expand only links within the already authorized document and exact revision."""
        if (
            not hits
            or not db.execute("SELECT 1 FROM sqlite_master WHERE name='chunk_context'").fetchone()
        ):
            return hits
        identities = [hit.chunk_id for hit in hits]
        placeholders = ",".join("?" for _ in identities)
        rows = db.execute(
            f"""SELECT l.chunk_id,c.id,c.page,c.section,c.text,c.locator
            FROM chunk_context l JOIN chunks c ON c.id=l.context_id
            JOIN chunks owner ON owner.id=l.chunk_id
            WHERE l.chunk_id IN ({placeholders}) AND c.doc_id=owner.doc_id
              AND c.revision=owner.revision ORDER BY l.chunk_id,c.ord""",
            identities,
        )
        contexts: dict[int, list[Fragment]] = {}
        owners = {hit.chunk_id: hit for hit in hits}
        for row in rows:
            contexts.setdefault(row["chunk_id"], []).append(
                replace(
                    owners[row["chunk_id"]],
                    chunk_id=row["id"],
                    page=row["page"],
                    section=row["section"],
                    text=row["text"],
                    locator=row["locator"],
                    context=(),
                )
            )
        return [replace(hit, context=tuple(contexts.get(hit.chunk_id, []))) for hit in hits]

    @staticmethod
    def _distinct_hits(
        rows: sqlite3.Cursor,
        k: int,
        company: str | None,
        permissions: set[str],
        query_terms: set[str],
    ) -> list[Fragment]:
        """Stop streaming as soon as the requested unique window is full."""
        fragments = []
        seen = set()
        for row in rows:
            content_key = (row["doc_id"], row["text"])
            if content_key in seen:
                continue
            seen.add(content_key)
            visibility = json.loads(row["visibility"])
            matched = query_terms.intersection(
                {canonical(term) for term in (row["tokens"] + " " + row["section_tokens"]).split()}
                | set(terms(row["title"]))
            )
            fragments.append(
                Fragment(
                    chunk_id=row["id"],
                    doc_id=row["doc_id"],
                    doc_title=row["title"],
                    company=(
                        "shared"
                        if "shared" in visibility
                        else company or min(permissions.intersection(visibility))
                    ),
                    doc_type=row["doc_type"],
                    page=row["page"],
                    section=row["section"],
                    text=row["text"],
                    score=row["score"],
                    coverage=len(matched) / len(query_terms),
                    visibility=tuple(sorted(visibility)),
                    owner=row["owner"],
                    revision=str(row["revision"]),
                    locator=row["locator"],
                )
            )
            if len(fragments) == k:
                break
        return fragments
