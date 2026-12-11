CREATE TABLE IF NOT EXISTS documents (
    id TEXT PRIMARY KEY,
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
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS corpus_documents (
    doc_id TEXT PRIMARY KEY REFERENCES documents(id) ON DELETE CASCADE,
    source_root TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS chunks (
    id INTEGER PRIMARY KEY,
    doc_id TEXT NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    ord INTEGER NOT NULL,
    page INTEGER,
    section TEXT,
    text TEXT NOT NULL,
    tokens TEXT NOT NULL,
    section_tokens TEXT NOT NULL DEFAULT '',
    token_count INTEGER,
    UNIQUE (doc_id, ord)
);
CREATE INDEX IF NOT EXISTS idx_chunks_doc ON chunks(doc_id);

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
