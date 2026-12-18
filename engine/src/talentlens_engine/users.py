"""User accounts and roles (M8, ADR-055).

TalentLens starts in single-user mode (one master password, ADR-001). An Admin can turn on
user accounts: the database key does not change; each person gets a key slot (the key
encrypted under their own password) and a role. Roles are enforced by the engine
(`security.rbac`), not only hidden in the UI.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any

from . import audit
from .db.database import Database
from .errors import EngineError, Forbidden, InvalidPassword
from .security.vault import Vault, make_slot, normalize_username, open_slot

ROLES = ("admin", "hr_manager", "recruiter", "hiring_manager")
RANK = {"hiring_manager": 0, "recruiter": 1, "hr_manager": 2, "admin": 3}
MAX_NAME = 64


class UserError(EngineError):
    status_code = 422
    code = "invalid_user"


def user_id(username: str) -> str:
    """Stable id from the user name: the same account created on two synchronised machines
    is one account, not a conflict."""
    return "u_" + hashlib.sha256(normalize_username(username).encode()).hexdigest()[:24]


def _public(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": row["id"],
        "username": row["username"],
        "display_name": row["display_name"] or row["username"],
        "role": row["role"],
        "active": bool(row["active"]),
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def _check_name(username: str) -> str:
    name = normalize_username(username)
    if not name or len(name) > MAX_NAME:
        raise UserError(f"A user name needs 1 to {MAX_NAME} characters.")
    if any(c in name for c in '\\/:*?"<>|'):
        raise UserError('A user name cannot contain \\ / : * ? " < > |')
    return name


def _check_role(role: str) -> str:
    if role not in ROLES:
        raise UserError("Unknown role.")
    return role


def lookup_salt(db: Database) -> str | None:
    row = db.query_one("SELECT value FROM workspace_meta WHERE key = 'lookup_salt'")
    return row["value"] if row else None


def enabled(db: Database) -> bool:
    return lookup_salt(db) is not None


def list_users(db: Database) -> list[dict[str, Any]]:
    rows = db.query("SELECT * FROM users ORDER BY active DESC, role, username")
    return [_public(r) for r in rows]


def get(db: Database, uid: str) -> dict[str, Any] | None:
    return db.query_one("SELECT * FROM users WHERE id = ?", (uid,))


def by_name(db: Database, username: str) -> dict[str, Any] | None:
    return db.query_one("SELECT * FROM users WHERE username = ?", (normalize_username(username),))


def write_vault(db: Database, vault: Vault) -> None:
    """Rewrite vault.json from the users table: one slot per active user."""
    salt = lookup_salt(db)
    if salt is None:
        return
    slots = [
        json.loads(r["slot_json"])
        for r in db.query("SELECT slot_json FROM users WHERE active = 1 AND slot_json IS NOT NULL")
    ]
    if slots:
        vault.write_slots(salt, slots)


def enable(db: Database, vault: Vault, key: bytes, *, username: str, display_name: str,
           password: str) -> dict[str, Any]:  # fmt: skip
    """Turn on user accounts; the person doing it becomes the first Admin."""
    if enabled(db):
        raise UserError("User accounts are already on.")
    name = _check_name(username)
    # Derived from the key (one-way), so two synchronised machines turning accounts on at
    # the same time pick the same value.
    salt = hashlib.sha256(b"talentlens-user-lookup|" + key).hexdigest()[:32]
    slot = make_slot(name, password, key, salt)
    uid = user_id(name)
    with db.transaction() as conn:
        conn.execute("INSERT INTO workspace_meta(key, value) VALUES ('lookup_salt', ?)", (salt,))
        conn.execute(
            "INSERT INTO users(id, username, display_name, role, slot_json, created_by)"
            " VALUES (?, ?, ?, 'admin', ?, ?)",
            (uid, name, display_name.strip()[:MAX_NAME], json.dumps(slot), audit.current_actor()),
        )
    write_vault(db, vault)
    audit.record(db, "users.enabled", entity_type="user", entity_id=uid,
                 details={"username": name})  # fmt: skip
    return _public(get(db, uid))


def create(db: Database, vault: Vault, key: bytes, *, username: str, display_name: str,
           role: str, password: str) -> dict[str, Any]:  # fmt: skip
    salt = lookup_salt(db)
    if salt is None:
        raise UserError("Turn on user accounts first.")
    name = _check_name(username)
    _check_role(role)
    if by_name(db, name):
        raise UserError("A user with this name already exists.", code="user_exists")
    slot = make_slot(name, password, key, salt)
    uid = user_id(name)
    db.execute(
        "INSERT INTO users(id, username, display_name, role, slot_json, created_by)"
        " VALUES (?, ?, ?, ?, ?, ?)",
        (uid, name, display_name.strip()[:MAX_NAME], role, json.dumps(slot),
         audit.current_actor()),
    )  # fmt: skip
    write_vault(db, vault)
    audit.record(db, "users.created", entity_type="user", entity_id=uid,
                 details={"username": name, "role": role})  # fmt: skip
    return _public(get(db, uid))


def _admins_left(db: Database, without: str) -> int:
    row = db.query_one(
        "SELECT count(*) AS n FROM users WHERE role = 'admin' AND active = 1 AND id <> ?",
        (without,),
    )
    return row["n"]


def update(db: Database, vault: Vault, uid: str, *, display_name: str | None = None,
           role: str | None = None, active: bool | None = None) -> dict[str, Any]:  # fmt: skip
    row = get(db, uid)
    if row is None:
        raise UserError("Unknown user.", code="not_found")
    demoting = (role is not None and role != "admin") or active is False
    if row["role"] == "admin" and row["active"] and demoting and _admins_left(db, uid) == 0:
        raise UserError("Keep at least one active Admin.", code="last_admin")
    changes: dict[str, Any] = {}
    if display_name is not None:
        changes["display_name"] = display_name.strip()[:MAX_NAME]
    if role is not None:
        changes["role"] = _check_role(role)
    if active is not None:
        changes["active"] = 1 if active else 0
        if not active:
            changes["slot_json"] = None  # the password no longer opens TalentLens
    if changes:
        sets = ", ".join(f"{k} = ?" for k in changes)
        db.execute(
            f"UPDATE users SET {sets}, updated_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now')"
            " WHERE id = ?",
            (*changes.values(), uid),
        )
        write_vault(db, vault)
        details = {k: v for k, v in changes.items() if k != "slot_json"}
        audit.record(db, "users.updated", entity_type="user", entity_id=uid, details=details)
    return _public(get(db, uid))


def set_password(db: Database, vault: Vault, key: bytes, uid: str, password: str, *,
                 by_admin: bool) -> None:  # fmt: skip
    """New key slot for this user (a reactivated account needs one too)."""
    row = get(db, uid)
    if row is None:
        raise UserError("Unknown user.", code="not_found")
    slot = make_slot(row["username"], password, key, lookup_salt(db))
    db.execute(
        "UPDATE users SET slot_json = ?, updated_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now')"
        " WHERE id = ?",
        (json.dumps(slot), uid),
    )
    write_vault(db, vault)
    action = "users.password_reset" if by_admin else "users.password_changed"
    audit.record(db, action, entity_type="user", entity_id=uid)


def check_password(db: Database, uid: str, password: str) -> None:
    row = get(db, uid)
    if row is None or not row["slot_json"]:
        raise InvalidPassword("The current password is not correct.")
    try:
        open_slot(json.loads(row["slot_json"]), password)
    except InvalidPassword as exc:
        raise InvalidPassword("The current password is not correct.") from exc


# --- job assignments (hiring managers see only their jobs) ----------------------------


def assigned_jobs(db: Database, uid: str) -> list[str]:
    return [
        r["job_id"]
        for r in db.query("SELECT job_id FROM job_assignments WHERE user_id = ?", (uid,))
    ]


def job_assignees(db: Database, job_id: str) -> list[dict[str, Any]]:
    rows = db.query(
        "SELECT u.* FROM job_assignments a JOIN users u ON u.id = a.user_id"
        " WHERE a.job_id = ? ORDER BY u.username",
        (job_id,),
    )
    return [_public(r) for r in rows]


def set_assignees(db: Database, job_id: str, user_ids: list[str]) -> list[dict[str, Any]]:
    if not db.query_one("SELECT id FROM job_profiles WHERE id = ?", (job_id,)):
        raise UserError("Unknown job.", code="not_found")
    wanted = set(user_ids)
    for uid in wanted:
        row = get(db, uid)
        if row is None or row["role"] != "hiring_manager":
            raise UserError("Only hiring managers are assigned to jobs.")
    current = {r["user_id"] for r in db.query(
        "SELECT user_id FROM job_assignments WHERE job_id = ?", (job_id,))}  # fmt: skip
    with db.transaction() as conn:
        for uid in current - wanted:
            conn.execute(
                "DELETE FROM job_assignments WHERE job_id = ? AND user_id = ?", (job_id, uid)
            )
        for uid in wanted - current:
            conn.execute(
                "INSERT INTO job_assignments(job_id, user_id) VALUES (?, ?)", (job_id, uid)
            )
    if wanted != current:
        audit.record(db, "jobs.assignees_changed", entity_type="job", entity_id=job_id,
                     details={"users": sorted(wanted)})  # fmt: skip
    return job_assignees(db, job_id)


def require_role(user: dict[str, Any] | None, minimum: str) -> None:
    if user is not None and RANK[user["role"]] < RANK[minimum]:
        raise Forbidden("Your role does not allow this.")
