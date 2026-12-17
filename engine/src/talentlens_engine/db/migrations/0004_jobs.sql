-- M3: job profiles, versions and matching runs.

CREATE TABLE job_profiles (
    id                 TEXT PRIMARY KEY,
    title              TEXT NOT NULL,
    status             TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('draft', 'open', 'closed')),
    current_version_id TEXT,
    origin             TEXT NOT NULL CHECK (origin IN ('manual', 'text', 'file', 'title', 'clone', 'sample')),
    created_at         TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    updated_at         TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    deleted_at         TEXT
);

-- Every change to a job's profile is a new immutable version; matches refer to a version.
CREATE TABLE job_versions (
    id               TEXT PRIMARY KEY,
    job_id           TEXT NOT NULL REFERENCES job_profiles(id) ON DELETE CASCADE,
    version          INTEGER NOT NULL,
    profile_json     TEXT NOT NULL,
    warnings_json    TEXT NOT NULL DEFAULT '[]',
    ai_run_id        TEXT,
    description_json TEXT,  -- bilingual job description generated for publishing
    created_at       TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    UNIQUE (job_id, version)
);

CREATE TABLE match_runs (
    id             TEXT PRIMARY KEY,
    job_id         TEXT NOT NULL REFERENCES job_profiles(id) ON DELETE CASCADE,
    job_version_id TEXT NOT NULL REFERENCES job_versions(id) ON DELETE CASCADE,
    status         TEXT NOT NULL CHECK (status IN ('running', 'done', 'failed', 'cancelled')),
    deep           INTEGER NOT NULL DEFAULT 1,  -- 0: stages 1-2 only (local)
    top_n          INTEGER NOT NULL,
    pool_id        TEXT,  -- optional: match only within a talent pool
    pool_size      INTEGER NOT NULL DEFAULT 0,  -- candidates in the index
    passed_knockout INTEGER NOT NULL DEFAULT 0,
    retrieved      INTEGER NOT NULL DEFAULT 0,
    evaluated      INTEGER NOT NULL DEFAULT 0,
    failed         INTEGER NOT NULL DEFAULT 0,
    cost_usd       REAL NOT NULL DEFAULT 0,
    error_code     TEXT,
    error_message  TEXT,
    started_at     TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    finished_at    TEXT
);
CREATE INDEX idx_match_runs_job ON match_runs(job_id, started_at);

CREATE TABLE match_results (
    run_id          TEXT NOT NULL REFERENCES match_runs(id) ON DELETE CASCADE,
    candidate_id    TEXT NOT NULL REFERENCES candidates(id) ON DELETE CASCADE,
    version_id      TEXT NOT NULL,
    retrieval_rank  INTEGER NOT NULL,
    prescore        REAL NOT NULL,       -- structured checks only (code)
    prescore_json   TEXT NOT NULL DEFAULT '{}',  -- per-criterion share met
    status          TEXT NOT NULL CHECK (status IN ('pending', 'running', 'done', 'failed', 'skipped')),
    score           REAL,                -- Final Match Score 0-100 (code, from criterion scores)
    tier            TEXT CHECK (tier IN ('strong', 'potential', 'stretch', 'not_a_match')),
    hidden_gem      INTEGER NOT NULL DEFAULT 0,
    confidence      REAL,
    result_json     TEXT,
    ai_run_id       TEXT,
    cached          INTEGER NOT NULL DEFAULT 0,
    error_code      TEXT,
    updated_at      TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    PRIMARY KEY (run_id, candidate_id)
) WITHOUT ROWID;
CREATE INDEX idx_match_results_candidate ON match_results(candidate_id);
