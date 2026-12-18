"""Which tables are synchronised, and the triggers that record local changes (ADR-056).

Every change made on this machine to a synchronised table goes through a trigger that
stamps it with a hybrid logical clock (wall-clock milliseconds, a counter, the device id),
records the winning clock of each changed column in `sync_clock` (or of the whole row for
an insert, column `*`) and queues the row in `sync_outbox`. A delete leaves a tombstone.
Changes applied from other machines run with `sync_apply.active = 1` and are not captured.

Derived data is not synchronised but rebuilt on each machine: the search index, facets and
vectors, AI cache and cost ledger, the processing queue, mail sources and settings.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

# Order is informative only: changes are applied with foreign keys off.
SYNC_TABLES: tuple[str, ...] = (
    "workspace_meta",
    "users",
    "job_profiles",
    "job_assignments",
    "job_versions",
    "candidates",
    "candidate_identity",
    "candidate_keys",
    "documents",
    "document_blobs",
    "candidate_versions",
    "candidate_self_id",
    "review_items",
    "corrections",
    "saved_searches",
    "tags",
    "candidate_tags",
    "pools",
    "pool_members",
    "candidate_cards",
    "ai_feedback",
    "match_runs",
    "match_results",
    "pairwise_results",
    "decision_memos",
    "applications",
    "stage_events",
    "notes",
    "reminders",
    "interview_kits",
    "scorecards",
    "email_templates",
    "emails",
    "assistant_messages",
    "fairness_reports",
    "audit_log",
)

# Columns that mean something only on the machine that wrote them.
LOCAL_COLUMNS: dict[str, frozenset[str]] = {
    "documents": frozenset({"source_id"}),  # mail sources are configured per machine
}

INSERT_ONLY = frozenset({"audit_log"})  # append-only: the database refuses edits

# Unique names that two computers can still both claim (a tag renamed on one to a name just
# created on the other): both rows stay, and the one with the larger key gets a suffix.
KEEP_BOTH: dict[str, str] = {"tags": "name"}

HLC_NOW = "CAST((julianday('now') - 2440587.5) * 86400000.0 AS INTEGER)"
HLC_TICK = (
    f"UPDATE sync_apply SET counter = CASE WHEN {HLC_NOW} > wall THEN 0 ELSE counter + 1 END,"
    f" wall = max(wall, {HLC_NOW}) WHERE id = 1"
)
HLC_VALUE = (
    "(SELECT printf('%013d-%05d-', wall, counter) ||"
    " (SELECT value FROM local_meta WHERE key = 'device_id') FROM sync_apply WHERE id = 1)"
)
CAPTURING = "(SELECT active FROM sync_apply WHERE id = 1) = 0"


@dataclass
class TableInfo:
    name: str
    columns: list[str]  # synchronised columns, in table order
    pk: list[str]
    notnull: set[str] = field(default_factory=set)
    fks: dict[str, str] = field(default_factory=dict)  # column -> parent table
    cascade: list[tuple[str, str, str]] = field(default_factory=list)  # (col, parent, action)
    uniques: list[list[str]] = field(default_factory=list)


def table_info(conn: Any, name: str) -> TableInfo:
    cols = conn.execute(f"PRAGMA table_info({name})").fetchall()
    local = LOCAL_COLUMNS.get(name, frozenset())
    info = TableInfo(
        name=name,
        columns=[c["name"] for c in cols if c["name"] not in local],
        pk=[c["name"] for c in sorted(cols, key=lambda c: c["pk"]) if c["pk"]],
        notnull={c["name"] for c in cols if c["notnull"] and c["dflt_value"] is None},
    )
    for fk in conn.execute(f"PRAGMA foreign_key_list({name})").fetchall():
        if fk["from"] in local:
            continue
        info.fks[fk["from"]] = fk["table"]
        info.cascade.append((fk["from"], fk["table"], fk["on_delete"]))
    for idx in conn.execute(f"PRAGMA index_list({name})").fetchall():
        if idx["unique"] and idx["origin"] != "pk":
            info.uniques.append(
                [r["name"] for r in conn.execute(f"PRAGMA index_info({idx['name']})").fetchall()]
            )
    return info


def all_info(conn: Any) -> dict[str, TableInfo]:
    present = {
        r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall()
    }
    return {t: table_info(conn, t) for t in SYNC_TABLES if t in present}


def _pk_json(info: TableInfo, ref: str) -> str:
    return "json_array(" + ", ".join(f"{ref}.{c}" for c in info.pk) + ")"


def _q(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def trigger_sql(info: TableInfo) -> list[str]:
    t = info.name
    new_pk, old_pk = _pk_json(info, "NEW"), _pk_json(info, "OLD")
    out = [
        f"CREATE TRIGGER sync_ins_{t} AFTER INSERT ON {t} WHEN {CAPTURING} BEGIN"
        f" {HLC_TICK};"
        f" DELETE FROM sync_tombstones WHERE tbl = {_q(t)} AND pk = {new_pk};"
        f" INSERT OR REPLACE INTO sync_clock(tbl, pk, col, hlc)"
        f" VALUES ({_q(t)}, {new_pk}, '*', {HLC_VALUE});"
        f" INSERT INTO sync_outbox(tbl, pk, op, cols, hlc)"
        f" VALUES ({_q(t)}, {new_pk}, 'upsert', NULL, {HLC_VALUE}); END"
    ]
    if t in INSERT_ONLY:
        return out
    data_cols = [c for c in info.columns if c not in info.pk]
    if data_cols:
        changed = " OR ".join(f"OLD.{c} IS NOT NEW.{c}" for c in data_cols)
        clocks = " ".join(
            f"INSERT OR REPLACE INTO sync_clock(tbl, pk, col, hlc) SELECT {_q(t)}, {new_pk},"
            f" {_q(c)}, {HLC_VALUE} WHERE OLD.{c} IS NOT NEW.{c};"
            for c in data_cols
        )
        col_list = " UNION ALL ".join(
            f"SELECT {_q(c)} AS c WHERE OLD.{c} IS NOT NEW.{c}" for c in data_cols
        )
        out.append(
            f"CREATE TRIGGER sync_upd_{t} AFTER UPDATE ON {t} WHEN {CAPTURING} AND ({changed})"
            f" BEGIN {HLC_TICK}; {clocks}"
            f" INSERT INTO sync_outbox(tbl, pk, op, cols, hlc) VALUES ({_q(t)}, {new_pk},"
            f" 'upsert', (SELECT json_group_array(c) FROM ({col_list})), {HLC_VALUE}); END"
        )
    out.append(
        f"CREATE TRIGGER sync_del_{t} AFTER DELETE ON {t} WHEN {CAPTURING} BEGIN"
        f" {HLC_TICK};"
        f" INSERT OR REPLACE INTO sync_tombstones(tbl, pk, hlc)"
        f" VALUES ({_q(t)}, {old_pk}, {HLC_VALUE});"
        f" DELETE FROM sync_clock WHERE tbl = {_q(t)} AND pk = {old_pk};"
        f" DELETE FROM sync_pending WHERE tbl = {_q(t)} AND pk = {old_pk};"
        f" INSERT INTO sync_outbox(tbl, pk, op, cols, hlc)"
        f" VALUES ({_q(t)}, {old_pk}, 'delete', NULL, {HLC_VALUE}); END"
    )
    return out


def drop_triggers(conn: Any) -> None:
    names = conn.execute(
        "SELECT name FROM sqlite_master WHERE type = 'trigger' AND name LIKE 'sync\\_%' ESCAPE '\\'"
    ).fetchall()
    for (name,) in names:
        conn.execute(f"DROP TRIGGER IF EXISTS {name}")


def install_triggers(conn: Any) -> int:
    """(Re)create the capture triggers for the current schema; returns how many."""
    drop_triggers(conn)
    n = 0
    for info in all_info(conn).values():
        for sql in trigger_sql(info):
            conn.execute(sql)
            n += 1
    return n
