-- M6: responsible-AI layer. Consent per candidate, retention holds and anonymization,
-- optional self-declared groups for the fairness monitor, a tamper-evident audit log.

ALTER TABLE candidates ADD COLUMN consent_status TEXT NOT NULL DEFAULT 'unknown'
    CHECK (consent_status IN ('unknown', 'given', 'refused', 'withdrawn'));
ALTER TABLE candidates ADD COLUMN consent_at TEXT;
ALTER TABLE candidates ADD COLUMN consent_note TEXT;
-- A recruiter can keep a record past the retention period (legal hold) until this date.
ALTER TABLE candidates ADD COLUMN hold_until TEXT;
-- Set when the retention policy removed identity, files and free text; scores stay.
ALTER TABLE candidates ADD COLUMN anonymized_at TEXT;
CREATE INDEX idx_candidates_retention ON candidates(anonymized_at, updated_at);

-- Optional, voluntary self-identification. Used ONLY by the fairness monitor to compare
-- outcomes across groups; never read by extraction, search, matching, scoring or the
-- assistant, never sent to an AI provider. Bands, not exact values.
CREATE TABLE candidate_self_id (
    candidate_id TEXT PRIMARY KEY REFERENCES candidates(id) ON DELETE CASCADE,
    gender       TEXT CHECK (gender IN ('woman', 'man', 'other', 'undisclosed')),
    age_band     TEXT CHECK (age_band IN ('under_30', '30_44', '45_plus', 'undisclosed')),
    nationality  TEXT CHECK (nationality IN ('local', 'other', 'undisclosed')),
    disability   TEXT CHECK (disability IN ('yes', 'no', 'undisclosed')),
    recorded_at  TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);

-- Fairness reports kept for the record (inputs are counts only, no identities).
CREATE TABLE fairness_reports (
    id          TEXT PRIMARY KEY,
    job_id      TEXT REFERENCES job_profiles(id) ON DELETE CASCADE,
    created_at  TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    report_json TEXT NOT NULL
);
CREATE INDEX idx_fairness_job ON fairness_reports(job_id, created_at);

-- Tamper evidence: each entry carries the hash of the previous one. Entries can be neither
-- changed nor deleted (the hash columns are filled once, for rows written before M6).
ALTER TABLE audit_log ADD COLUMN prev_hash TEXT;
ALTER TABLE audit_log ADD COLUMN hash TEXT;

CREATE TRIGGER audit_log_no_update BEFORE UPDATE ON audit_log
WHEN OLD.hash IS NOT NULL
BEGIN
    SELECT RAISE(ABORT, 'the audit log is append-only');
END;

CREATE TRIGGER audit_log_no_delete BEFORE DELETE ON audit_log
BEGIN
    SELECT RAISE(ABORT, 'the audit log is append-only');
END;
