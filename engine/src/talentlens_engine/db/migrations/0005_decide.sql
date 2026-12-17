-- M4: comparison room, pairwise tie-breaker and decision memos.

-- 'rank': a job's ranking run (stages 1-3). 'compare': AI evaluation of candidates picked by
-- the recruiter in the comparison room (no knock-out filter, never replaces the ranking).
ALTER TABLE match_runs ADD COLUMN kind TEXT NOT NULL DEFAULT 'rank' CHECK (kind IN ('rank', 'compare'));

CREATE TABLE pairwise_results (
    id               TEXT PRIMARY KEY,
    job_id           TEXT NOT NULL REFERENCES job_profiles(id) ON DELETE CASCADE,
    job_version_id   TEXT NOT NULL,
    a_id             TEXT NOT NULL REFERENCES candidates(id) ON DELETE CASCADE,
    b_id             TEXT NOT NULL REFERENCES candidates(id) ON DELETE CASCADE,
    a_version_id     TEXT NOT NULL,
    b_version_id     TEXT NOT NULL,
    status           TEXT NOT NULL CHECK (status IN ('running', 'done', 'failed')),
    result_json      TEXT,
    ai_run_ids_json  TEXT NOT NULL DEFAULT '[]',
    cost_usd         REAL NOT NULL DEFAULT 0,
    error_code       TEXT,
    created_at       TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);
CREATE INDEX idx_pairwise_job ON pairwise_results(job_id, created_at);

CREATE TABLE decision_memos (
    id                 TEXT PRIMARY KEY,
    job_id             TEXT NOT NULL REFERENCES job_profiles(id) ON DELETE CASCADE,
    job_version_id     TEXT NOT NULL,
    candidate_ids_json TEXT NOT NULL,   -- in the order shown in the memo
    recommended_id     TEXT,            -- the recruiter's pick, if any (the memo argues it)
    memo_json          TEXT NOT NULL,
    language           TEXT NOT NULL,
    ai_run_id          TEXT,
    created_at         TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);
CREATE INDEX idx_memos_job ON decision_memos(job_id, created_at);
