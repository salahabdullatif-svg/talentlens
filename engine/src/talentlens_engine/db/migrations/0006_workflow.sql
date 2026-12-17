-- M5: hiring workflow (pipeline, decision log, notes, reminders), interview kits and
-- scorecards, email templates and the outbox, and the talent assistant's conversations.

-- One card per (job, candidate) on the job's Kanban board.
CREATE TABLE applications (
    id            TEXT PRIMARY KEY,
    sync_id       TEXT,
    job_id        TEXT NOT NULL REFERENCES job_profiles(id) ON DELETE CASCADE,
    candidate_id  TEXT NOT NULL REFERENCES candidates(id) ON DELETE CASCADE,
    stage         TEXT NOT NULL DEFAULT 'new' CHECK (stage IN (
                      'new', 'screened', 'shortlisted', 'interview', 'offer',
                      'hired', 'rejected', 'on_hold')),
    position      REAL NOT NULL DEFAULT 0,  -- order inside a column
    source        TEXT NOT NULL DEFAULT 'manual' CHECK (source IN (
                      'manual', 'match', 'search', 'compare', 'rediscovery')),
    created_at    TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    updated_at    TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    created_by    TEXT NOT NULL DEFAULT 'local-admin',
    UNIQUE (job_id, candidate_id)
);
CREATE INDEX idx_applications_candidate ON applications(candidate_id);
CREATE INDEX idx_applications_stage ON applications(job_id, stage, position);

-- Decision log: every stage change is a human decision with a written reason.
CREATE TABLE stage_events (
    id             TEXT PRIMARY KEY,
    application_id TEXT NOT NULL REFERENCES applications(id) ON DELETE CASCADE,
    job_id         TEXT NOT NULL,
    candidate_id   TEXT NOT NULL REFERENCES candidates(id) ON DELETE CASCADE,
    from_stage     TEXT,
    to_stage       TEXT NOT NULL,
    reason         TEXT NOT NULL CHECK (length(trim(reason)) > 0),
    actor          TEXT NOT NULL DEFAULT 'local-admin',
    created_at     TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);
CREATE INDEX idx_stage_events_app ON stage_events(application_id, created_at);
CREATE INDEX idx_stage_events_candidate ON stage_events(candidate_id, created_at);
CREATE TRIGGER stage_events_append_only BEFORE UPDATE ON stage_events
BEGIN
    SELECT RAISE(ABORT, 'the decision log is append-only');
END;

CREATE TABLE notes (
    id           TEXT PRIMARY KEY,
    sync_id      TEXT,
    candidate_id TEXT NOT NULL REFERENCES candidates(id) ON DELETE CASCADE,
    job_id       TEXT REFERENCES job_profiles(id) ON DELETE SET NULL,
    body         TEXT NOT NULL CHECK (length(trim(body)) > 0),
    rating       INTEGER CHECK (rating BETWEEN 1 AND 5),
    actor        TEXT NOT NULL DEFAULT 'local-admin',
    created_at   TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    updated_at   TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);
CREATE INDEX idx_notes_candidate ON notes(candidate_id, created_at);

CREATE TABLE reminders (
    id           TEXT PRIMARY KEY,
    sync_id      TEXT,
    candidate_id TEXT NOT NULL REFERENCES candidates(id) ON DELETE CASCADE,
    job_id       TEXT REFERENCES job_profiles(id) ON DELETE SET NULL,
    due_at       TEXT NOT NULL,
    text         TEXT NOT NULL CHECK (length(trim(text)) > 0),
    done_at      TEXT,
    actor        TEXT NOT NULL DEFAULT 'local-admin',
    created_at   TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);
CREATE INDEX idx_reminders_due ON reminders(done_at, due_at);
CREATE INDEX idx_reminders_candidate ON reminders(candidate_id);

-- AI interview kit for one candidate and one job version, and the interviewers' scorecards.
CREATE TABLE interview_kits (
    id             TEXT PRIMARY KEY,
    job_id         TEXT NOT NULL REFERENCES job_profiles(id) ON DELETE CASCADE,
    job_version_id TEXT NOT NULL,
    candidate_id   TEXT NOT NULL REFERENCES candidates(id) ON DELETE CASCADE,
    cv_version_id  TEXT NOT NULL,
    kit_json       TEXT NOT NULL,
    language       TEXT NOT NULL,
    ai_run_id      TEXT,
    created_at     TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);
CREATE INDEX idx_kits_candidate ON interview_kits(candidate_id, job_id, created_at);

CREATE TABLE scorecards (
    id             TEXT PRIMARY KEY,
    kit_id         TEXT NOT NULL REFERENCES interview_kits(id) ON DELETE CASCADE,
    candidate_id   TEXT NOT NULL REFERENCES candidates(id) ON DELETE CASCADE,
    interviewer    TEXT NOT NULL,
    ratings_json   TEXT NOT NULL DEFAULT '{}',   -- criterion id -> 1..4 and a comment
    recommendation TEXT CHECK (recommendation IN ('strong_yes', 'yes', 'no', 'strong_no')),
    summary        TEXT NOT NULL DEFAULT '',
    created_at     TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    updated_at     TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);
CREATE INDEX idx_scorecards_kit ON scorecards(kit_id);

-- Email templates (built-in ones can be edited and reset) and the outbox. Nothing is sent
-- without an explicit approval recorded on the message.
CREATE TABLE email_templates (
    id         TEXT PRIMARY KEY,
    kind       TEXT NOT NULL CHECK (kind IN ('acknowledgment', 'interview_invite', 'regret', 'custom')),
    language   TEXT NOT NULL CHECK (language IN ('ar', 'en')),
    name       TEXT NOT NULL,
    subject    TEXT NOT NULL,
    body       TEXT NOT NULL,
    builtin    INTEGER NOT NULL DEFAULT 0,
    updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);

CREATE TABLE emails (
    id           TEXT PRIMARY KEY,
    candidate_id TEXT REFERENCES candidates(id) ON DELETE CASCADE,
    job_id       TEXT REFERENCES job_profiles(id) ON DELETE SET NULL,
    template_id  TEXT,
    kind         TEXT NOT NULL,
    language     TEXT NOT NULL,
    to_addr      TEXT NOT NULL,
    subject      TEXT NOT NULL,
    body         TEXT NOT NULL,
    status       TEXT NOT NULL DEFAULT 'draft' CHECK (status IN (
                     'draft', 'sending', 'sent', 'failed', 'discarded', 'copied')),
    approved_by  TEXT,
    approved_at  TEXT,
    sent_at      TEXT,
    error        TEXT,
    created_at   TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);
CREATE INDEX idx_emails_candidate ON emails(candidate_id, created_at);

-- Talent assistant conversations (answers keep their citations).
CREATE TABLE assistant_messages (
    id           TEXT PRIMARY KEY,
    thread_id    TEXT NOT NULL,
    role         TEXT NOT NULL CHECK (role IN ('user', 'assistant')),
    content_json TEXT NOT NULL,
    ai_run_id    TEXT,
    created_at   TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);
CREATE INDEX idx_assistant_thread ON assistant_messages(thread_id, created_at);
