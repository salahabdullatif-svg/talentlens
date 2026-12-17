-- TalentLens schema v3 (M2): search index, classification facets, saved searches, tags,
-- pools and Candidate Intelligence Cards.
-- The index is derived data: it is rebuilt from the current profile versions whenever the
-- taxonomy or the index format changes (settings key "search.index_version").

-- One row per active, non-deleted candidate (others are removed from the index).
-- `rid` is the rowid shared with the full-text and vector
-- table, so a candidate's index entries can be deleted together.
CREATE TABLE candidate_facets (
    rid                  INTEGER PRIMARY KEY,
    candidate_id         TEXT NOT NULL UNIQUE REFERENCES candidates(id) ON DELETE CASCADE,
    version_id           TEXT NOT NULL,
    isco                 TEXT,
    role                 TEXT,
    seniority            INTEGER NOT NULL,
    experience_months    INTEGER NOT NULL DEFAULT 0,
    education            INTEGER NOT NULL DEFAULT 0,
    current_country      TEXT,
    latest_activity_year INTEGER,
    taxonomy_version     TEXT NOT NULL,
    updated_at           TEXT NOT NULL,  -- copy of candidates.updated_at, for sorting
    embedded_version     TEXT,  -- version_id whose text is in candidate_vec
    embedded_model       TEXT,
    indexed_at           TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);
CREATE INDEX idx_facets_isco ON candidate_facets(isco);
CREATE INDEX idx_facets_seniority ON candidate_facets(seniority);
CREATE INDEX idx_facets_experience ON candidate_facets(experience_months);
CREATE INDEX idx_facets_country ON candidate_facets(current_country);
CREATE INDEX idx_facets_updated ON candidate_facets(updated_at);

-- The full classification, kept apart so filter scans read only the narrow table above.
CREATE TABLE candidate_classification (
    rid                 INTEGER PRIMARY KEY REFERENCES candidate_facets(rid) ON DELETE CASCADE,
    classification_json TEXT NOT NULL
);

-- Multi-valued facets: role, skill, country (of experience or current), language,
-- industry, employer group. `num` holds months (country), CEFR rank (language) or the
-- last year used (skill).
CREATE TABLE candidate_facet_values (
    kind         TEXT NOT NULL CHECK (kind IN
                   ('role', 'skill', 'country', 'language', 'industry', 'employer_group')),
    value        TEXT NOT NULL,
    candidate_id TEXT NOT NULL REFERENCES candidates(id) ON DELETE CASCADE,
    num          INTEGER,
    PRIMARY KEY (kind, value, candidate_id)
) WITHOUT ROWID;
CREATE INDEX idx_facet_values_candidate ON candidate_facet_values(candidate_id);

-- Keyword index over Arabic-normalized text (match_key), rowid = candidate_facets.rid.
-- `names` is searched only when blind mode is off.
CREATE VIRTUAL TABLE candidate_fts USING fts5(
    titles, skills, body, names,
    tokenize = "unicode61 remove_diacritics 2 tokenchars '#+&'"
);

-- Embeddings from the local model (float32 blobs; see search/vectors.py).
CREATE TABLE candidate_vectors (
    rid       INTEGER PRIMARY KEY REFERENCES candidate_facets(rid) ON DELETE CASCADE,
    model     TEXT NOT NULL,
    embedding BLOB NOT NULL
);

CREATE TABLE saved_searches (
    id          TEXT PRIMARY KEY,
    name        TEXT NOT NULL,
    query_json  TEXT NOT NULL,
    created_at  TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    updated_at  TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    last_run_at TEXT
);

-- A smart tag carries a saved query (`rule_json`) and applies to whoever matches it.
CREATE TABLE tags (
    id         TEXT PRIMARY KEY,
    name       TEXT NOT NULL UNIQUE,
    color      TEXT NOT NULL DEFAULT 'slate',
    rule_json  TEXT,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);

CREATE TABLE candidate_tags (
    candidate_id TEXT NOT NULL REFERENCES candidates(id) ON DELETE CASCADE,
    tag_id       TEXT NOT NULL REFERENCES tags(id) ON DELETE CASCADE,
    created_at   TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    PRIMARY KEY (tag_id, candidate_id)
) WITHOUT ROWID;
CREATE INDEX idx_candidate_tags_candidate ON candidate_tags(candidate_id);

CREATE TABLE pools (
    id          TEXT PRIMARY KEY,
    name        TEXT NOT NULL,
    description TEXT,
    kind        TEXT NOT NULL DEFAULT 'pool' CHECK (kind IN ('pool', 'shortlist')),
    created_at  TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    updated_at  TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);

CREATE TABLE pool_members (
    pool_id      TEXT NOT NULL REFERENCES pools(id) ON DELETE CASCADE,
    candidate_id TEXT NOT NULL REFERENCES candidates(id) ON DELETE CASCADE,
    note         TEXT,
    added_at     TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    PRIMARY KEY (pool_id, candidate_id)
) WITHOUT ROWID;
CREATE INDEX idx_pool_members_candidate ON pool_members(candidate_id);

-- Candidate Intelligence Card: role-independent evaluation of one profile version.
CREATE TABLE candidate_cards (
    id             TEXT PRIMARY KEY,
    candidate_id   TEXT NOT NULL REFERENCES candidates(id) ON DELETE CASCADE,
    version_id     TEXT NOT NULL,
    status         TEXT NOT NULL CHECK (status IN ('running', 'done', 'failed')),
    prompt_name    TEXT NOT NULL,
    prompt_version INTEGER NOT NULL,
    rubric_version INTEGER NOT NULL,
    model          TEXT,
    ai_run_id      TEXT,
    cached         INTEGER NOT NULL DEFAULT 0,
    card_json      TEXT,
    score          REAL,
    confidence     REAL,
    error_code     TEXT,
    error_message  TEXT,
    created_at     TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    updated_at     TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);
CREATE INDEX idx_cards_candidate ON candidate_cards(candidate_id, created_at);

-- "Report error" on any AI output (Section 7).
CREATE TABLE ai_feedback (
    id          TEXT PRIMARY KEY,
    target_type TEXT NOT NULL,
    target_id   TEXT NOT NULL,
    ai_run_id   TEXT,
    note        TEXT NOT NULL,
    created_at  TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);
