CREATE TABLE IF NOT EXISTS documents (
    id TEXT PRIMARY KEY,
    logical_id TEXT NOT NULL,
    corpus_id TEXT NOT NULL,
    deleted INTEGER NOT NULL DEFAULT 0, -- 0 active, 1 manually deleted, 2 absent from mirror
    owner TEXT,
    title TEXT NOT NULL,
    source_path TEXT NOT NULL,
    doc_type TEXT NOT NULL,
    visibility TEXT NOT NULL CHECK (json_valid(visibility) AND json_type(visibility) = 'array'),
    doc_date TEXT,
    counterparty TEXT,
    pages INTEGER,
    chars INTEGER,
    has_text_layer INTEGER,
    ocr_used INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'indexed',
    content_hash TEXT,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(corpus_id,logical_id)
);

CREATE TABLE IF NOT EXISTS corpus_documents (
    doc_id TEXT PRIMARY KEY REFERENCES documents(id) ON DELETE CASCADE,
    source_root TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS revisions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    doc_id TEXT NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    title TEXT NOT NULL,
    doc_type TEXT NOT NULL,
    fingerprint TEXT NOT NULL,
    valid_from TEXT NOT NULL,
    valid_to TEXT,
    content_hash TEXT,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CHECK (valid_to IS NULL OR valid_from < valid_to)
);
CREATE INDEX IF NOT EXISTS idx_effective ON revisions(doc_id, valid_from DESC,id DESC);

CREATE TABLE IF NOT EXISTS document_events (
    doc_id TEXT NOT NULL,
    action TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS chunks (
    revision INTEGER NOT NULL REFERENCES revisions(id) ON DELETE CASCADE,
    locator TEXT,
    id INTEGER PRIMARY KEY,
    doc_id TEXT NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    ord INTEGER NOT NULL,
    page INTEGER,
    section TEXT,
    text TEXT NOT NULL,
    tokens TEXT NOT NULL,
    section_tokens TEXT NOT NULL DEFAULT '',
    token_count INTEGER,
    UNIQUE (revision, ord)
);
CREATE INDEX IF NOT EXISTS idx_chunks_doc ON chunks(doc_id);

CREATE TABLE IF NOT EXISTS chunk_context (
    chunk_id INTEGER NOT NULL REFERENCES chunks(id) ON DELETE CASCADE,
    context_id INTEGER NOT NULL REFERENCES chunks(id) ON DELETE CASCADE,
    PRIMARY KEY (chunk_id, context_id),
    CHECK (chunk_id <> context_id)
);

CREATE VIRTUAL TABLE IF NOT EXISTS chunks_fts USING fts5(
    tokens, section_tokens, content='chunks', content_rowid='id', tokenize='unicode61'
);
CREATE TRIGGER IF NOT EXISTS chunks_fts_insert AFTER INSERT ON chunks BEGIN
    INSERT INTO chunks_fts (rowid, tokens, section_tokens)
    VALUES (new.id, new.tokens, new.section_tokens);
END;
CREATE TRIGGER IF NOT EXISTS chunks_fts_delete AFTER DELETE ON chunks BEGIN
    INSERT INTO chunks_fts (chunks_fts, rowid, tokens, section_tokens)
    VALUES ('delete', old.id, old.tokens, old.section_tokens);
END;
CREATE TRIGGER IF NOT EXISTS chunks_fts_update AFTER UPDATE ON chunks BEGIN
    INSERT INTO chunks_fts (chunks_fts, rowid, tokens, section_tokens)
    VALUES ('delete', old.id, old.tokens, old.section_tokens);
    INSERT INTO chunks_fts (rowid, tokens, section_tokens)
    VALUES (new.id, new.tokens, new.section_tokens);
END;

CREATE TABLE IF NOT EXISTS answers (
    cache_key TEXT PRIMARY KEY,
    payload TEXT NOT NULL,
    ts TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS jobs (
    id TEXT PRIMARY KEY, kind TEXT NOT NULL, payload TEXT NOT NULL,
    state TEXT NOT NULL, attempts INTEGER NOT NULL DEFAULT 0,
    progress INTEGER NOT NULL DEFAULT 0,
    error_code TEXT,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    finished_at TEXT,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE UNIQUE INDEX IF NOT EXISTS active_rebuild ON jobs(kind) WHERE kind='reindex' AND state IN ('pending','running','retrying');
CREATE TABLE IF NOT EXISTS evaluations (
    id TEXT PRIMARY KEY, payload TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS garbage (digest TEXT PRIMARY KEY);

PRAGMA user_version=2;


CREATE TABLE IF NOT EXISTS corpus_publications (
    corpus_id TEXT PRIMARY KEY,
    snapshot_path TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);


CREATE TABLE IF NOT EXISTS artifact_garbage (
    corpus_id TEXT NOT NULL, doc_id TEXT NOT NULL, source_path TEXT NOT NULL,
    snapshot_path TEXT NOT NULL,
    PRIMARY KEY(corpus_id,doc_id)
);
