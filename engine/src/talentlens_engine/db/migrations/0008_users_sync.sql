-- M8: user accounts with roles (ADR-055) and encrypted multi-machine sync (ADR-056).

-- One row per person. The key slot (the database key encrypted under a key derived from the
-- user's password) is kept here so it travels with sync; vault.json is rewritten from it.
CREATE TABLE users (
    id           TEXT PRIMARY KEY,
    username     TEXT NOT NULL,  -- normalized (trimmed, case-folded)
    display_name TEXT NOT NULL DEFAULT '',
    role         TEXT NOT NULL CHECK (role IN ('admin', 'hr_manager', 'recruiter', 'hiring_manager')),
    active       INTEGER NOT NULL DEFAULT 1,
    slot_json    TEXT,
    created_at   TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    updated_at   TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    created_by   TEXT
);
CREATE UNIQUE INDEX idx_users_username ON users(username);

-- Jobs a hiring manager may see (view-only).
CREATE TABLE job_assignments (
    job_id     TEXT NOT NULL REFERENCES job_profiles(id) ON DELETE CASCADE,
    user_id    TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    PRIMARY KEY (job_id, user_id)
);
CREATE INDEX idx_job_assignments_user ON job_assignments(user_id);

-- Workspace-wide values shared by every machine (the user-name lookup salt).
CREATE TABLE workspace_meta (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

-- This machine only: never synchronised, replaced when a machine joins from a snapshot.
CREATE TABLE local_meta (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
INSERT INTO local_meta(key, value) VALUES ('device_id', lower(hex(randomblob(8))));

-- Each machine keeps its own audit chain; entries from other machines arrive by sync.
ALTER TABLE audit_log ADD COLUMN device TEXT;
DROP TRIGGER audit_log_no_update;
UPDATE audit_log SET device = (SELECT value FROM local_meta WHERE key = 'device_id');
CREATE TRIGGER audit_log_no_update BEFORE UPDATE ON audit_log
WHEN OLD.hash IS NOT NULL
BEGIN
    SELECT RAISE(ABORT, 'the audit log is append-only');
END;
CREATE INDEX idx_audit_device ON audit_log(device);

-- Sync bookkeeping (used only once sync is turned on).
-- Changes made on this machine, waiting to be written to the shared folder.
CREATE TABLE sync_outbox (
    seq       INTEGER PRIMARY KEY AUTOINCREMENT,
    tbl       TEXT NOT NULL,
    pk        TEXT NOT NULL,  -- JSON array of the primary-key values
    op        TEXT NOT NULL CHECK (op IN ('upsert', 'delete')),
    cols      TEXT,           -- JSON array of changed columns (NULL = whole row)
    hlc       TEXT NOT NULL
);

-- Winning version of each synchronised column ('*' = the row as inserted).
CREATE TABLE sync_clock (
    tbl  TEXT NOT NULL,
    pk   TEXT NOT NULL,
    col  TEXT NOT NULL,
    hlc  TEXT NOT NULL,
    PRIMARY KEY (tbl, pk, col)
) WITHOUT ROWID;

-- Deleted rows: a delete wins over any edit and the row is never brought back.
CREATE TABLE sync_tombstones (
    tbl  TEXT NOT NULL,
    pk   TEXT NOT NULL,
    hlc  TEXT NOT NULL,
    PRIMARY KEY (tbl, pk)
) WITHOUT ROWID;

-- How far this machine has read each machine's change files.
CREATE TABLE sync_peers (
    device_id  TEXT PRIMARY KEY,
    last_seq   INTEGER NOT NULL DEFAULT 0,
    last_seen  TEXT
);

-- 1 while applying changes from other machines, so they are not captured again.
CREATE TABLE sync_apply (
    id     INTEGER PRIMARY KEY CHECK (id = 1),
    active INTEGER NOT NULL DEFAULT 0,
    wall   INTEGER NOT NULL DEFAULT 0,  -- hybrid logical clock: last physical milliseconds
    counter INTEGER NOT NULL DEFAULT 0
);
INSERT INTO sync_apply(id, active) VALUES (1, 0);

-- Two machines created rows with the same unique key (for example the same tag name): the
-- row with the smaller key wins everywhere and the other key is redirected to it.
CREATE TABLE sync_alias (
    tbl    TEXT NOT NULL,
    pk     TEXT NOT NULL,
    winner TEXT NOT NULL,
    PRIMARY KEY (tbl, pk)
) WITHOUT ROWID;

-- Column edits that arrived before the row itself (from a third machine).
CREATE TABLE sync_pending (
    tbl   TEXT NOT NULL,
    pk    TEXT NOT NULL,
    col   TEXT NOT NULL,
    value TEXT,            -- JSON
    hlc   TEXT NOT NULL,
    PRIMARY KEY (tbl, pk, col)
) WITHOUT ROWID;

-- The decision log stays append-only for the app. The one exception is sync merging two
-- applications for the same job and candidate (made on two computers): their entries are
-- moved to the surviving application, on every computer alike.
DROP TRIGGER stage_events_append_only;
CREATE TRIGGER stage_events_append_only BEFORE UPDATE ON stage_events
WHEN (SELECT active FROM sync_apply WHERE id = 1) = 0
BEGIN
    SELECT RAISE(ABORT, 'the decision log is append-only');
END;
