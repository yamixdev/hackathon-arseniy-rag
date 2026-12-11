import json
import re
from collections import Counter
from dataclasses import dataclass

import snowballstemmer

from app.db.database import Database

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
        "я",
        "вы",
    ]
)
FOLLOW_UP = re.compile(
    r"\b(он|она|оно|они|его|ее|их|него|нее|ним|них|ней|этот|этого|этой|эти|этих|там)\b"
)


def words(text: str) -> list[str]:
    return WORDS.findall(text.casefold().replace("ё", "е"))


def terms(text: str) -> list[str]:
    significant = (word for word in words(text) if word not in STOP_WORDS)
    stemmer = snowballstemmer.stemmer("russian")
    return [stemmer.stemWord(word) if "а" <= word[0] <= "я" else word for word in significant]


COMPANIES = (
    ("mielta", "Миэлта", "parent"),
    ("smartagro", "СмартАгро", "subsidiary"),
    ("agrodinamika", "Агродинамика", "subsidiary"),
)
COMPANY_IDS = frozenset(company for company, _, _ in COMPANIES)
COMPANY_SQL = ", ".join(f"'{company}'" for company in (*sorted(COMPANY_IDS), "shared"))
VISIBLE = f"""EXISTS (

        SELECT 1 FROM json_each(d.visibility) AS v
        WHERE v.value IN ({COMPANY_SQL}) AND (:company IS NULL OR v.value IN ('shared', :company))
)"""


@dataclass(frozen=True)
class Fragment:
    chunk_id: int
    doc_id: str
    doc_title: str
    company: str
    doc_type: str
    page: int | None
    section: str | None
    text: str
    score: float
    coverage: float


class Knowledge:
    def __init__(self, database: Database) -> None:
        self.db = database

    def stats(self) -> dict:
        with self.db.connect() as db:
            row = db.execute(
                """SELECT count(*) AS documents,
                    (SELECT count(*) FROM chunks JOIN documents d ON d.id = chunks.doc_id
                     WHERE d.status = 'indexed') AS chunks,
                    max(d.created_at) AS indexed_at
                    FROM documents d WHERE d.status = 'indexed'"""
            ).fetchone()
        stats = dict(row)
        if stats["indexed_at"]:
            stats["indexed_at"] = stats["indexed_at"].replace(" ", "T") + "Z"
        return stats

    def companies(self) -> list[dict]:
        with self.db.connect() as db:
            counts = dict(
                db.execute(
                    """SELECT v.value, count(DISTINCT d.id)
                    FROM documents d, json_each(d.visibility) v
                    WHERE d.status = 'indexed' GROUP BY v.value"""
                ).fetchall()
            )
        return [
            {"id": company_id, "name": name, "kind": kind, "documents": counts.get(company_id, 0)}
            for company_id, name, kind in COMPANIES
        ]

    def search(self, query: str, company: str | None = None, k: int = 8) -> list[Fragment]:
        query_terms = set(terms(query))
        if not query_terms:
            return []
        with self.db.connect() as db:
            rows = db.execute(
                f"""SELECT c.id, c.doc_id, d.title, d.doc_type, d.visibility,
                    c.page, c.section, c.text, c.tokens, c.section_tokens,
                    -bm25(chunks_fts, 1.0, 0.4) AS score
                    FROM chunks_fts JOIN chunks c ON c.id = chunks_fts.rowid
                    JOIN documents d ON d.id = c.doc_id
                    WHERE chunks_fts MATCH :expression AND d.status = 'indexed' AND {VISIBLE}
                    ORDER BY score DESC, c.id
                    LIMIT :limit""",
                {
                    "expression": " OR ".join(f'"{term}"' for term in sorted(query_terms)),
                    "company": company,
                    "limit": max(50, k),
                },
            ).fetchall()
        fragments = []
        seen = set()
        per_section = Counter()
        for row in rows:
            section_key = (row["doc_id"], row["section"])
            content_key = (row["doc_id"], row["text"])
            if content_key in seen or per_section[section_key] >= 2:
                continue
            seen.add(content_key)
            per_section[section_key] += 1
            visibility = json.loads(row["visibility"])
            matched = query_terms.intersection(
                (row["tokens"] + " " + row["section_tokens"]).split()
            )
            fragments.append(
                Fragment(
                    chunk_id=row["id"],
                    doc_id=row["doc_id"],
                    doc_title=row["title"],
                    company=(
                        "shared"
                        if "shared" in visibility
                        else company or next(value for value in visibility if value in COMPANY_IDS)
                    ),
                    doc_type=row["doc_type"],
                    page=row["page"],
                    section=row["section"],
                    text=row["text"],
                    score=row["score"],
                    coverage=len(matched) / len(query_terms),
                )
            )
            if len(fragments) == k:
                break
        return fragments

    def get_cached(self, cache_key: str) -> str | None:
        with self.db.connect() as db:
            row = db.execute(
                "SELECT payload FROM answers WHERE cache_key = ? AND ts >= datetime('now', '-1 day')",
                (cache_key,),
            ).fetchone()
        return row["payload"] if row else None

    def cache(self, cache_key: str, payload: str) -> None:
        with self.db.connect() as db:
            db.execute("DELETE FROM answers WHERE ts < datetime('now', '-1 day')")
            db.execute(
                """INSERT INTO answers (cache_key, payload) VALUES (?, ?)
                ON CONFLICT(cache_key) DO UPDATE SET payload = excluded.payload, ts = CURRENT_TIMESTAMP""",
                (cache_key, payload),
            )
