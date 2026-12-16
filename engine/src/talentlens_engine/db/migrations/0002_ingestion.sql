-- TalentLens schema v2 (M1): documents, candidates, versions, identity, processing queue,
-- review queue, reviewer corrections, sources and the AI response cache.
-- The whole file is inside the SQLCipher database, so original files and identity data
-- are encrypted at rest with the vault key (ADR-003). Profiles are stored as validated
-- JSON documents (ADR-018); columns used for filtering are copied next to them.

CREATE TABLE ai_cache (
    key          TEXT PRIMARY KEY,
    run_id       TEXT NOT NULL,
    model        TEXT NOT NULL,
    output_json  TEXT NOT NULL,
    created_at   TEXT NOT NULL
);

CREATE TABLE sources (
    id              TEXT PRIMARY KEY,
    kind            TEXT NOT NULL CHECK (kind IN ('folder', 'imap')),
    name            TEXT NOT NULL,
    config_json     TEXT NOT NULL DEFAULT '{}',
    enabled         INTEGER NOT NULL DEFAULT 1,
    last_checked_at TEXT,
    last_error      TEXT,
    created_at      TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    updated_at      TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    deleted_at      TEXT
);

-- What a source has already delivered (file path + size + mtime, or IMAP message id).
CREATE TABLE source_seen (
    source_id  TEXT NOT NULL REFERENCES sources(id) ON DELETE CASCADE,
    ref        TEXT NOT NULL,
    seen_at    TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    PRIMARY KEY (source_id, ref)
);

CREATE TABLE candidates (
    id                 TEXT PRIMARY KEY,
    sync_id            TEXT,
    status             TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'archived')),
    current_version_id TEXT,
    headline           TEXT,
    city               TEXT,
    country            TEXT,
    primary_language   TEXT,
    experience_months  INTEGER,
    confidence         REAL,
    created_at         TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    updated_at         TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    deleted_at         TEXT,
    created_by         TEXT NOT NULL DEFAULT 'local'
);
CREATE INDEX idx_candidates_updated ON candidates(updated_at);

-- Direct identifiers and protected attributes: never sent to an AI provider, never used
-- in scoring. Shown only when blind mode is off (Section 4).
CREATE TABLE candidate_identity (
    candidate_id    TEXT PRIMARY KEY REFERENCES candidates(id) ON DELETE CASCADE,
    name            TEXT,
    name_skeleton   TEXT,
    emails_json     TEXT NOT NULL DEFAULT '[]',
    phones_json     TEXT NOT NULL DEFAULT '[]',
    links_json      TEXT NOT NULL DEFAULT '[]',
    address         TEXT,
    id_numbers_json TEXT NOT NULL DEFAULT '[]',
    protected_json  TEXT NOT NULL DEFAULT '{}',
    updated_at      TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);
CREATE INDEX idx_identity_skeleton ON candidate_identity(name_skeleton);

-- Normalized contact keys for duplicate detection.
CREATE TABLE candidate_keys (
    candidate_id TEXT NOT NULL REFERENCES candidates(id) ON DELETE CASCADE,
    kind         TEXT NOT NULL CHECK (kind IN ('email', 'phone')),
    value        TEXT NOT NULL,
    PRIMARY KEY (kind, value, candidate_id)
);

CREATE TABLE documents (
    id            TEXT PRIMARY KEY,
    sha256        TEXT NOT NULL,
    filename      TEXT NOT NULL,
    file_type     TEXT,
    size_bytes    INTEGER NOT NULL,
    source_id     TEXT REFERENCES sources(id) ON DELETE SET NULL,
    source_ref    TEXT,
    status        TEXT NOT NULL DEFAULT 'queued'
                  CHECK (status IN ('queued', 'processing', 'waiting', 'done', 'failed', 'duplicate')),
    duplicate_of  TEXT,
    candidate_id  TEXT REFERENCES candidates(id) ON DELETE SET NULL,
    page_count    INTEGER,
    pages_json    TEXT,
    quality       REAL,
    language      TEXT,
    ocr_used      INTEGER NOT NULL DEFAULT 0,
    findings_json TEXT NOT NULL DEFAULT '[]',
    warnings_json TEXT NOT NULL DEFAULT '[]',
    error_code    TEXT,
    error_message TEXT,
    created_at    TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    updated_at    TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    deleted_at    TEXT
);
CREATE INDEX idx_documents_sha ON documents(sha256);
CREATE INDEX idx_documents_status ON documents(status);
CREATE INDEX idx_documents_candidate ON documents(candidate_id);

CREATE TABLE document_blobs (
    document_id TEXT PRIMARY KEY REFERENCES documents(id) ON DELETE CASCADE,
    data        BLOB NOT NULL
);

CREATE TABLE candidate_versions (
    id              TEXT PRIMARY KEY,
    candidate_id    TEXT NOT NULL REFERENCES candidates(id) ON DELETE CASCADE,
    document_id     TEXT REFERENCES documents(id) ON DELETE SET NULL,
    version         INTEGER NOT NULL,
    profile_json    TEXT NOT NULL,
    confidence      REAL NOT NULL,
    evidence_total  INTEGER NOT NULL DEFAULT 0,
    evidence_found  INTEGER NOT NULL DEFAULT 0,
    origin          TEXT NOT NULL CHECK (origin IN ('ai', 'review', 'manual')),
    ai_run_id       TEXT,
    model           TEXT,
    prompt_version  INTEGER,
    diff_json       TEXT NOT NULL DEFAULT '[]',
    created_at      TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    UNIQUE (candidate_id, version)
);

CREATE TABLE jobs (
    id           TEXT PRIMARY KEY,
    kind         TEXT NOT NULL CHECK (kind IN ('process_document')),
    document_id  TEXT NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    status       TEXT NOT NULL DEFAULT 'pending'
                 CHECK (status IN ('pending', 'running', 'blocked', 'done', 'failed', 'cancelled')),
    attempts     INTEGER NOT NULL DEFAULT 0,
    next_run_at  TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    last_error   TEXT,
    created_at   TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    updated_at   TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);
CREATE INDEX idx_jobs_ready ON jobs(status, next_run_at);

CREATE TABLE review_items (
    id           TEXT PRIMARY KEY,
    kind         TEXT NOT NULL CHECK (kind IN ('extraction', 'possible_duplicate')),
    candidate_id TEXT REFERENCES candidates(id) ON DELETE CASCADE,
    version_id   TEXT REFERENCES candidate_versions(id) ON DELETE CASCADE,
    document_id  TEXT REFERENCES documents(id) ON DELETE CASCADE,
    other_candidate_id TEXT REFERENCES candidates(id) ON DELETE CASCADE,
    reasons_json TEXT NOT NULL DEFAULT '[]',
    status       TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'resolved', 'dismissed')),
    resolution   TEXT,
    created_at   TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    resolved_at  TEXT
);
CREATE INDEX idx_review_open ON review_items(status, created_at);

CREATE TABLE corrections (
    id          TEXT PRIMARY KEY,
    version_id  TEXT REFERENCES candidate_versions(id) ON DELETE SET NULL,
    path        TEXT NOT NULL,
    before_value TEXT,
    after_value  TEXT,
    created_at  TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);
CREATE INDEX idx_corrections_at ON corrections(created_at);
