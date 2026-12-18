"""Append-only, tamper-evident audit trail of views, exports, decisions and security events.

Each entry stores the SHA-256 of the previous entry's hash and its own content, so removing,
reordering or editing a row breaks the chain (`verify`). The database also refuses UPDATE
and DELETE on the table. The chain detects changes made outside the app; it is not a
signature (anyone holding the vault key could rebuild it), see docs/COMPLIANCE.md.
"""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from typing import Any

from ulid import ULID

from .db.database import Database

LOCAL_USER = "local-admin"  # single-user mode (ADR-001)
GENESIS = "0" * 64

# Who is signed in on this machine (user accounts, M8). One desktop session = one person.
_actor = LOCAL_USER


def set_actor(name: str | None) -> None:
    global _actor
    _actor = name or LOCAL_USER


def current_actor() -> str:
    return _actor


def _device(conn: Any) -> str | None:
    row = conn.execute("SELECT value FROM local_meta WHERE key = 'device_id'").fetchone()
    return row[0] if row else None


def _now() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def _digest(prev: str, row: dict[str, Any]) -> str:
    body = json.dumps(
        [row["id"], row["at"], row["actor"], row["action"], row["entity_type"],
         row["entity_id"], row["details_json"]],
        ensure_ascii=False, separators=(",", ":"),
    )  # fmt: skip
    return hashlib.sha256((prev + "\n" + body).encode("utf-8")).hexdigest()


def _append(conn: Any, row: dict[str, Any]) -> None:
    # Each machine has its own chain (M8 sync): entries from other machines arrive sealed.
    device = _device(conn)
    last = conn.execute(
        "SELECT hash FROM audit_log WHERE hash IS NOT NULL AND device IS ?"
        " ORDER BY rowid DESC LIMIT 1",
        (device,),
    ).fetchone()
    prev = last[0] if last else GENESIS
    conn.execute(
        "INSERT INTO audit_log(id, at, actor, action, entity_type, entity_id, details_json,"
        " prev_hash, hash, device) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (row["id"], row["at"], row["actor"], row["action"], row["entity_type"],
         row["entity_id"], row["details_json"], prev, _digest(prev, row), device),
    )  # fmt: skip


def record(
    db: Database,
    action: str,
    *,
    entity_type: str | None = None,
    entity_id: str | None = None,
    details: dict[str, Any] | None = None,
    actor: str | None = None,
) -> None:
    actor = actor or _actor
    row = {
        "id": str(ULID()), "at": _now(), "actor": actor, "action": action,
        "entity_type": entity_type, "entity_id": entity_id,
        "details_json": json.dumps(details or {}, ensure_ascii=False, sort_keys=True),
    }  # fmt: skip
    # BEGIN IMMEDIATE takes SQLite's write lock, so workers on other connections cannot
    # interleave between reading the last hash and appending.
    with db._lock:  # noqa: SLF001 - the chain needs the connection's own lock
        conn = db._conn  # noqa: SLF001
        if conn.in_transaction:
            _append(conn, row)
            return
    with db.transaction() as conn:
        _append(conn, row)


def seal_legacy(db: Database) -> int:
    """Chain the rows written before the hash columns existed (once, after migration)."""
    with db.transaction() as conn:
        rows = conn.execute(
            "SELECT rowid AS rid, * FROM audit_log WHERE hash IS NULL ORDER BY rowid"
        ).fetchall()
        if not rows:
            return 0
        device = _device(conn)
        last = conn.execute(
            "SELECT hash FROM audit_log WHERE hash IS NOT NULL AND device IS ?"
            " ORDER BY rowid DESC LIMIT 1",
            (device,),
        ).fetchone()
        prev = last[0] if last else GENESIS
        for r in rows:
            h = _digest(prev, dict(r))
            conn.execute(
                "UPDATE audit_log SET prev_hash = ?, hash = ?, device = ? WHERE rowid = ?",
                (prev, h, device, r["rid"]),
            )
            prev = h
    return len(rows)


def verify(db: Database) -> dict[str, Any]:
    """Recompute every machine's chain. Returns the first broken entry, if any; `head` is
    this machine's latest hash, `chains` the number of machines in the log."""
    prev: dict[str | None, str] = {}
    n = 0
    for r in db.query("SELECT * FROM audit_log ORDER BY rowid"):
        n += 1
        if r["hash"] is None:
            return {"ok": False, "entries": n, "broken_at": r["id"], "reason": "unsealed"}
        p = prev.get(r["device"], GENESIS)
        if r["prev_hash"] != p:
            return {"ok": False, "entries": n, "broken_at": r["id"], "reason": "missing_entry"}
        if _digest(p, r) != r["hash"]:
            return {"ok": False, "entries": n, "broken_at": r["id"], "reason": "altered"}
        prev[r["device"]] = r["hash"]
    local = db.query_one("SELECT value FROM local_meta WHERE key = 'device_id'")
    head = prev.get(local["value"] if local else None, GENESIS)
    return {"ok": True, "entries": n, "head": head, "chains": max(len(prev), 1)}


def entries(
    db: Database,
    *,
    action: str | None = None,
    entity_type: str | None = None,
    entity_id: str | None = None,
    since: str | None = None,
    until: str | None = None,
    limit: int = 200,
    offset: int = 0,
) -> dict[str, Any]:
    where, params = ["1 = 1"], []
    if action:
        where.append("(action = ? OR action LIKE ?)")
        params += [action, action.rstrip(".") + ".%"]
    if entity_type:
        where.append("entity_type = ?")
        params.append(entity_type)
    if entity_id:
        where.append("entity_id = ?")
        params.append(entity_id)
    if since:
        where.append("at >= ?")
        params.append(since)
    if until:
        where.append("at <= ?")
        params.append(until)
    w = " AND ".join(where)
    rows = db.query(
        f"SELECT id, at, actor, action, entity_type, entity_id, details_json, hash FROM audit_log"
        f" WHERE {w} ORDER BY rowid DESC LIMIT ? OFFSET ?",
        (*params, limit, offset),
    )
    for r in rows:
        r["details"] = json.loads(r.pop("details_json") or "{}")
    total = db.query_one(f"SELECT count(*) AS n FROM audit_log WHERE {w}", tuple(params))["n"]
    actions = [r["action"] for r in db.query("SELECT DISTINCT action FROM audit_log ORDER BY 1")]
    return {"items": rows, "total": total, "actions": actions}
