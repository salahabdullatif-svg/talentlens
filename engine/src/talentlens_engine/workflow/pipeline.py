"""Hiring workflow (Section 3.9): a Kanban pipeline per job, the decision log, notes,
reminders, the candidate timeline and talent re-discovery.

Every stage change is a human decision and needs a written reason; nothing here moves a
candidate on its own, and no stage is ever set by an AI output."""

from __future__ import annotations

import json
from datetime import UTC, date, datetime, timedelta
from typing import Any

from .. import audit
from ..db.database import Database
from ..errors import EngineError
from ..jobs import store as jobs
from ..jobs.match import knockout_sql
from ..jobs.profile import JobProfile
from ..jobs.scoring import TIER_ORDER, prescore
from ..library.store import new_id, stable_id
from ..taxonomy.classify import load_taxonomy

STAGES = ("new", "screened", "shortlisted", "interview", "offer", "hired", "rejected", "on_hold")
OPEN_STAGES = ("new", "screened", "shortlisted", "interview", "offer")
SOURCES = ("manual", "match", "search", "compare", "rediscovery")
STALE_DAYS = 14  # a card that has not moved for this long is flagged on the dashboard
REDISCOVERY_LIMIT = 10
REDISCOVERY_MIN_PRESCORE = 50.0
_PAST_STAGE_RANK = {"hired": 0, "offer": 1, "interview": 2, "shortlisted": 3, "on_hold": 4,
                    "rejected": 5, "screened": 6, "new": 7}  # fmt: skip


class WorkflowError(EngineError):
    status_code = 422
    code = "invalid_workflow"


class ReasonRequired(EngineError):
    status_code = 422
    code = "reason_required"


class NotFound(EngineError):
    status_code = 404
    code = "not_found"


def _now() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ")[:-4] + "Z"


def _clean(text: str | None, limit: int = 2000) -> str:
    return (text or "").strip()[:limit]


# --- applications ---------------------------------------------------------------------------


def _app(db: Database, app_id: str) -> dict[str, Any]:
    row = db.query_one("SELECT * FROM applications WHERE id = ?", (app_id,))
    if not row:
        raise NotFound("This pipeline card no longer exists.")
    return dict(row)


def add(
    db: Database,
    job_id: str,
    candidate_ids: list[str],
    *,
    source: str = "manual",
    reason: str = "",
) -> dict[str, Any]:
    """Put candidates in the job's New column. Candidates already in the pipeline are left
    where they are and reported."""
    if source not in SOURCES:
        raise WorkflowError(f"Unknown source {source!r}.")
    job = jobs.get_job(db, job_id)
    if job["status"] == "closed":
        raise WorkflowError("This job is closed.", code="job_closed")
    ids = list(dict.fromkeys(candidate_ids))
    known = {
        r["id"]
        for r in db.query(
            "SELECT id FROM candidates WHERE deleted_at IS NULL AND status = 'active'"
            " AND id IN (SELECT value FROM json_each(?))",
            (json.dumps(ids),),
        )
    }
    existing = {
        r["candidate_id"]
        for r in db.query(
            "SELECT candidate_id FROM applications WHERE job_id = ?"
            " AND candidate_id IN (SELECT value FROM json_each(?))",
            (job_id, json.dumps(ids)),
        )
    }
    top = db.query_one(
        "SELECT coalesce(min(position), 0) AS p FROM applications WHERE job_id = ? AND stage = 'new'",
        (job_id,),
    )["p"]
    added = []
    with db.transaction() as conn:
        for cid in ids:
            if cid not in known or cid in existing:
                continue
            top -= 1
            app_id = stable_id("app", job_id, cid)
            conn.execute(
                "INSERT INTO applications (id, job_id, candidate_id, stage, position, source)"
                " VALUES (?, ?, ?, 'new', ?, ?)",
                (app_id, job_id, cid, top, source),
            )
            conn.execute(
                "INSERT INTO stage_events (id, application_id, job_id, candidate_id, from_stage,"
                " to_stage, reason) VALUES (?, ?, ?, ?, NULL, 'new', ?)",
                (new_id(), app_id, job_id, cid, _clean(reason) or f"source:{source}"),
            )
            added.append(app_id)
    if added:
        audit.record(db, "pipeline.add", entity_type="job", entity_id=job_id,
                     details={"count": len(added), "source": source})  # fmt: skip
    return {
        "added": len(added),
        "already": sorted(existing),
        "unknown": sorted(set(ids) - known),
        "application_ids": added,
    }


def move(
    db: Database,
    app_id: str,
    to_stage: str,
    reason: str,
    *,
    before_id: str | None = None,
) -> dict[str, Any]:
    """Change a card's stage (a decision: the reason is required and logged) and/or its place
    in the column (not a decision: no reason needed)."""
    if to_stage not in STAGES:
        raise WorkflowError(f"Unknown stage {to_stage!r}.")
    app = _app(db, app_id)
    changing = to_stage != app["stage"]
    reason = _clean(reason)
    if changing and not reason:
        raise ReasonRequired("Write the reason for this decision.")
    # Place: just above `before_id`, or at the bottom of the column.
    if before_id:
        ref = db.query_one(
            "SELECT position FROM applications WHERE id = ? AND job_id = ? AND stage = ?",
            (before_id, app["job_id"], to_stage),
        )
        if not ref:
            raise WorkflowError("The card to place this one above is not in that column.")
        prev = db.query_one(
            "SELECT max(position) AS p FROM applications WHERE job_id = ? AND stage = ?"
            " AND position < ? AND id != ?",
            (app["job_id"], to_stage, ref["position"], app_id),
        )["p"]
        position = (ref["position"] + prev) / 2 if prev is not None else ref["position"] - 1
    else:
        bottom = db.query_one(
            "SELECT max(position) AS p FROM applications WHERE job_id = ? AND stage = ? AND id != ?",
            (app["job_id"], to_stage, app_id),
        )["p"]
        position = app["position"] if not changing and bottom is None else (bottom or 0) + 1
    with db.transaction() as conn:
        conn.execute(
            "UPDATE applications SET stage = ?, position = ?, updated_at = ? WHERE id = ?",
            (to_stage, position, _now() if changing else app["updated_at"], app_id),
        )
        if changing:
            conn.execute(
                "INSERT INTO stage_events (id, application_id, job_id, candidate_id, from_stage,"
                " to_stage, reason) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (new_id(), app_id, app["job_id"], app["candidate_id"], app["stage"], to_stage,
                 reason),
            )  # fmt: skip
    if changing:
        audit.record(db, "pipeline.move", entity_type="application", entity_id=app_id,
                     details={"from": app["stage"], "to": to_stage})  # fmt: skip
    return _app(db, app_id)


def _latest_match(db: Database, job_id: str, candidate_id: str) -> dict[str, Any] | None:
    row = db.query_one(
        "SELECT r.score, r.tier, r.hidden_gem FROM match_results r JOIN match_runs m"
        " ON m.id = r.run_id WHERE m.job_id = ? AND r.candidate_id = ? AND r.status = 'done'"
        " ORDER BY m.started_at DESC LIMIT 1",
        (job_id, candidate_id),
    )
    return dict(row) if row else None


def _days(since: str, today: date) -> int:
    return max(0, (today - date.fromisoformat(since[:10])).days)


def board(db: Database, job_id: str, *, blind: bool, today: date | None = None) -> dict[str, Any]:
    job = jobs.get_job(db, job_id)
    today = today or date.today()
    rows = db.query(
        "SELECT a.*, i.name, c.headline, f.experience_months,"
        " (SELECT count(*) FROM notes n WHERE n.candidate_id = a.candidate_id"
        "   AND (n.job_id = a.job_id OR n.job_id IS NULL)) AS notes,"
        " (SELECT round(avg(rating), 1) FROM notes n WHERE n.candidate_id = a.candidate_id"
        "   AND n.job_id = a.job_id AND n.rating IS NOT NULL) AS rating,"
        " (SELECT min(due_at) FROM reminders r WHERE r.candidate_id = a.candidate_id"
        "   AND r.done_at IS NULL) AS next_reminder,"
        " (SELECT reason FROM stage_events e WHERE e.application_id = a.id"
        "   ORDER BY e.created_at DESC, e.rowid DESC LIMIT 1) AS last_reason"
        " FROM applications a JOIN candidates c ON c.id = a.candidate_id"
        " LEFT JOIN candidate_identity i ON i.candidate_id = a.candidate_id"
        " LEFT JOIN candidate_facets f ON f.candidate_id = a.candidate_id"
        " WHERE a.job_id = ? AND c.deleted_at IS NULL ORDER BY a.position, a.created_at",
        (job_id,),
    )
    columns: dict[str, list[dict[str, Any]]] = {s: [] for s in STAGES}
    for r in rows:
        m = _latest_match(db, job_id, r["candidate_id"])
        columns[r["stage"]].append(
            {
                "id": r["id"],
                "candidate_id": r["candidate_id"],
                "name": None if blind else r["name"],
                "headline": r["headline"],
                "experience_months": r["experience_months"],
                "stage": r["stage"],
                "source": r["source"],
                "days_in_stage": _days(r["updated_at"], today),
                "stale": r["stage"] in OPEN_STAGES and _days(r["updated_at"], today) >= STALE_DAYS,
                "score": m["score"] if m else None,
                "tier": m["tier"] if m else None,
                "hidden_gem": bool(m["hidden_gem"]) if m else False,
                "notes": r["notes"],
                "rating": r["rating"],
                "next_reminder": r["next_reminder"],
                "last_reason": r["last_reason"],
            }
        )
    return {
        "job": {"id": job_id, "title": job["title"], "status": job["status"]},
        "stages": list(STAGES),
        "columns": columns,
        "total": len(rows),
    }


def for_candidate(db: Database, candidate_id: str) -> list[dict[str, Any]]:
    return [
        dict(r)
        for r in db.query(
            "SELECT a.id, a.job_id, j.title, j.status AS job_status, a.stage, a.source,"
            " a.updated_at FROM applications a JOIN job_profiles j ON j.id = a.job_id"
            " WHERE a.candidate_id = ? AND j.deleted_at IS NULL ORDER BY a.updated_at DESC",
            (candidate_id,),
        )
    ]


def decision_log(
    db: Database,
    *,
    job_id: str | None = None,
    candidate_id: str | None = None,
    blind: bool = False,
    limit: int = 500,
) -> list[dict[str, Any]]:
    where, params = ["1 = 1"], []
    if job_id:
        where.append("e.job_id = ?")
        params.append(job_id)
    if candidate_id:
        where.append("e.candidate_id = ?")
        params.append(candidate_id)
    rows = db.query(
        "SELECT e.*, j.title, i.name FROM stage_events e"
        " LEFT JOIN job_profiles j ON j.id = e.job_id"
        " LEFT JOIN candidate_identity i ON i.candidate_id = e.candidate_id"
        f" WHERE {' AND '.join(where)} ORDER BY e.created_at DESC, e.rowid DESC LIMIT ?",
        (*params, limit),
    )
    out = []
    for r in rows:
        d = dict(r)
        if blind:
            d["name"] = None
        out.append(d)
    return out


# --- notes and reminders --------------------------------------------------------------------


def _candidate(db: Database, candidate_id: str) -> None:
    if not db.query_one(
        "SELECT 1 AS ok FROM candidates WHERE id = ? AND deleted_at IS NULL", (candidate_id,)
    ):
        raise NotFound("Candidate not found.")


def add_note(
    db: Database, candidate_id: str, body: str, *, job_id: str | None = None,
    rating: int | None = None,
) -> dict[str, Any]:  # fmt: skip
    _candidate(db, candidate_id)
    body = _clean(body, 10_000)
    if not body:
        raise WorkflowError("A note cannot be empty.")
    if rating is not None and not 1 <= rating <= 5:
        raise WorkflowError("Ratings go from 1 to 5.")
    if job_id:
        jobs.get_job(db, job_id)
    nid = new_id()
    db.execute(
        "INSERT INTO notes (id, candidate_id, job_id, body, rating) VALUES (?, ?, ?, ?, ?)",
        (nid, candidate_id, job_id, body, rating),
    )
    return dict(db.query_one("SELECT * FROM notes WHERE id = ?", (nid,)))


def update_note(db: Database, note_id: str, body: str, rating: int | None) -> dict[str, Any]:
    body = _clean(body, 10_000)
    if not body:
        raise WorkflowError("A note cannot be empty.")
    if rating is not None and not 1 <= rating <= 5:
        raise WorkflowError("Ratings go from 1 to 5.")
    if not db.query_one("SELECT 1 AS ok FROM notes WHERE id = ?", (note_id,)):
        raise NotFound("Note not found.")
    db.execute(
        "UPDATE notes SET body = ?, rating = ?, updated_at = ? WHERE id = ?",
        (body, rating, _now(), note_id),
    )
    return dict(db.query_one("SELECT * FROM notes WHERE id = ?", (note_id,)))


def delete_note(db: Database, note_id: str) -> None:
    db.execute("DELETE FROM notes WHERE id = ?", (note_id,))


def notes(db: Database, candidate_id: str) -> list[dict[str, Any]]:
    return [
        dict(r)
        for r in db.query(
            "SELECT n.*, j.title FROM notes n LEFT JOIN job_profiles j ON j.id = n.job_id"
            " WHERE n.candidate_id = ? ORDER BY n.created_at DESC",
            (candidate_id,),
        )
    ]


def add_reminder(
    db: Database, candidate_id: str, due_at: str, text: str, *, job_id: str | None = None
) -> dict[str, Any]:
    _candidate(db, candidate_id)
    text = _clean(text, 500)
    if not text:
        raise WorkflowError("Write what the reminder is about.")
    try:
        due = datetime.fromisoformat(due_at.replace("Z", "+00:00"))
    except ValueError as e:
        raise WorkflowError("The reminder date is not valid.") from e
    rid = new_id()
    db.execute(
        "INSERT INTO reminders (id, candidate_id, job_id, due_at, text) VALUES (?, ?, ?, ?, ?)",
        (rid, candidate_id, job_id, due.isoformat()[:19], text),
    )
    return dict(db.query_one("SELECT * FROM reminders WHERE id = ?", (rid,)))


def complete_reminder(db: Database, reminder_id: str, done: bool = True) -> dict[str, Any]:
    if not db.query_one("SELECT 1 AS ok FROM reminders WHERE id = ?", (reminder_id,)):
        raise NotFound("Reminder not found.")
    db.execute(
        "UPDATE reminders SET done_at = ? WHERE id = ?", (_now() if done else None, reminder_id)
    )
    return dict(db.query_one("SELECT * FROM reminders WHERE id = ?", (reminder_id,)))


def delete_reminder(db: Database, reminder_id: str) -> None:
    db.execute("DELETE FROM reminders WHERE id = ?", (reminder_id,))


def reminders(
    db: Database,
    *,
    candidate_id: str | None = None,
    open_only: bool = False,
    blind: bool = False,
) -> list[dict[str, Any]]:
    where, params = ["c.deleted_at IS NULL"], []
    if candidate_id:
        where.append("r.candidate_id = ?")
        params.append(candidate_id)
    if open_only:
        where.append("r.done_at IS NULL")
    rows = db.query(
        "SELECT r.*, i.name, c.headline, j.title FROM reminders r"
        " JOIN candidates c ON c.id = r.candidate_id"
        " LEFT JOIN candidate_identity i ON i.candidate_id = r.candidate_id"
        " LEFT JOIN job_profiles j ON j.id = r.job_id"
        f" WHERE {' AND '.join(where)} ORDER BY r.done_at IS NOT NULL, r.due_at",
        tuple(params),
    )
    return [{**dict(r), "name": None if blind else r["name"]} for r in rows]


# --- timeline -------------------------------------------------------------------------------


def timeline(db: Database, candidate_id: str) -> list[dict[str, Any]]:
    """Everything that happened to one candidate, newest first."""
    _candidate(db, candidate_id)
    ev: list[dict[str, Any]] = []
    c = db.query_one("SELECT created_at FROM candidates WHERE id = ?", (candidate_id,))
    ev.append({"at": c["created_at"], "kind": "created"})
    for r in db.query(
        "SELECT created_at, filename FROM documents WHERE candidate_id = ?", (candidate_id,)
    ):
        ev.append({"at": r["created_at"], "kind": "document", "detail": r["filename"]})
    for r in db.query(
        "SELECT e.created_at, e.from_stage, e.to_stage, e.reason, e.job_id, j.title"
        " FROM stage_events e LEFT JOIN job_profiles j ON j.id = e.job_id"
        " WHERE e.candidate_id = ?",
        (candidate_id,),
    ):
        ev.append({"at": r["created_at"], "kind": "stage", "from": r["from_stage"],
                   "to": r["to_stage"], "reason": r["reason"], "job_id": r["job_id"],
                   "job": r["title"]})  # fmt: skip
    for r in db.query(
        "SELECT n.created_at, n.body, n.rating, j.title FROM notes n"
        " LEFT JOIN job_profiles j ON j.id = n.job_id WHERE n.candidate_id = ?",
        (candidate_id,),
    ):
        ev.append({"at": r["created_at"], "kind": "note", "detail": r["body"][:200],
                   "rating": r["rating"], "job": r["title"]})  # fmt: skip
    for r in db.query(
        "SELECT created_at, due_at, text, done_at FROM reminders WHERE candidate_id = ?",
        (candidate_id,),
    ):
        ev.append({"at": r["created_at"], "kind": "reminder", "detail": r["text"],
                   "due_at": r["due_at"], "done": r["done_at"] is not None})  # fmt: skip
    for r in db.query(
        "SELECT m.started_at, r.score, r.tier, j.title, m.job_id FROM match_results r"
        " JOIN match_runs m ON m.id = r.run_id JOIN job_profiles j ON j.id = m.job_id"
        " WHERE r.candidate_id = ? AND r.status = 'done'",
        (candidate_id,),
    ):
        ev.append({"at": r["started_at"], "kind": "match", "score": r["score"],
                   "tier": r["tier"], "job": r["title"], "job_id": r["job_id"]})  # fmt: skip
    for r in db.query(
        "SELECT k.created_at, j.title FROM interview_kits k"
        " JOIN job_profiles j ON j.id = k.job_id WHERE k.candidate_id = ?",
        (candidate_id,),
    ):
        ev.append({"at": r["created_at"], "kind": "kit", "job": r["title"]})
    for r in db.query(
        "SELECT coalesce(sent_at, created_at) AS at, kind, status, subject FROM emails"
        " WHERE candidate_id = ? AND status IN ('sent', 'copied', 'failed')",
        (candidate_id,),
    ):
        ev.append({"at": r["at"], "kind": "email", "detail": r["subject"],
                   "template": r["kind"], "status": r["status"]})  # fmt: skip
    ev.sort(key=lambda e: e["at"] or "", reverse=True)
    return ev


# --- dashboard health -----------------------------------------------------------------------


def health(db: Database, today: date | None = None) -> dict[str, Any]:
    today = today or date.today()
    stale_before = (today - timedelta(days=STALE_DAYS)).isoformat()
    per_job = []
    for j in db.query(
        "SELECT id, title FROM job_profiles WHERE deleted_at IS NULL AND status = 'open'"
        " ORDER BY created_at"
    ):
        counts = {s: 0 for s in STAGES}
        for r in db.query(
            "SELECT a.stage, count(*) AS n FROM applications a JOIN candidates c"
            " ON c.id = a.candidate_id WHERE a.job_id = ? AND c.deleted_at IS NULL"
            " GROUP BY a.stage",
            (j["id"],),
        ):
            counts[r["stage"]] = r["n"]
        stale = db.query_one(
            "SELECT count(*) AS n FROM applications WHERE job_id = ? AND stage IN"
            " ('new', 'screened', 'shortlisted', 'interview', 'offer') AND updated_at < ?",
            (j["id"], stale_before),
        )["n"]
        per_job.append({"job_id": j["id"], "title": j["title"], "counts": counts,
                        "active": sum(counts[s] for s in OPEN_STAGES), "stale": stale})  # fmt: skip
    due = db.query_one(
        "SELECT count(*) AS n FROM reminders r JOIN candidates c ON c.id = r.candidate_id"
        " WHERE r.done_at IS NULL AND c.deleted_at IS NULL AND r.due_at <= ?",
        (today.isoformat() + "T23:59:59",),
    )["n"]
    return {
        "jobs": per_job,
        "reminders_due": due,
        "stale_days": STALE_DAYS,
        "stale": sum(j["stale"] for j in per_job),
    }


# --- talent re-discovery --------------------------------------------------------------------


def rediscovery(
    db: Database,
    job_id: str,
    *,
    blind: bool,
    today: date | None = None,
    limit: int = REDISCOVERY_LIMIT,
) -> dict[str, Any]:
    """Strong past applicants for a job: people who reached the shortlist or later in another
    job's pipeline, or were rated a strong or potential match for another job, who pass this
    job's knock-outs and fit its structured criteria. Computed in code; nobody is added
    to the pipeline until the recruiter does it."""
    job = jobs.get_job(db, job_id)
    profile = JobProfile.model_validate(job["profile"])
    past: dict[str, dict[str, Any]] = {}
    for r in db.query(
        "SELECT a.candidate_id, a.stage, a.job_id, j.title FROM applications a"
        " JOIN job_profiles j ON j.id = a.job_id WHERE a.job_id != ? AND j.deleted_at IS NULL"
        " AND a.stage IN ('shortlisted', 'interview', 'offer', 'hired', 'on_hold', 'rejected')",
        (job_id,),
    ):
        # Rejected only counts if the person got as far as an interview.
        if r["stage"] == "rejected" and not db.query_one(
            "SELECT 1 AS ok FROM stage_events WHERE job_id = ? AND candidate_id = ?"
            " AND to_stage IN ('interview', 'offer')",
            (r["job_id"], r["candidate_id"]),
        ):
            continue
        cur = past.setdefault(r["candidate_id"], {"stage": None, "tier": None})
        if cur["stage"] is None or _PAST_STAGE_RANK[r["stage"]] < cur["stage"]["rank"]:
            cur["stage"] = {"stage": r["stage"], "job_id": r["job_id"], "job": r["title"],
                            "rank": _PAST_STAGE_RANK[r["stage"]]}  # fmt: skip
    for r in db.query(
        "SELECT r.candidate_id, r.tier, r.score, m.job_id, j.title FROM match_results r"
        " JOIN match_runs m ON m.id = r.run_id JOIN job_profiles j ON j.id = m.job_id"
        " WHERE m.job_id != ? AND j.deleted_at IS NULL AND r.status = 'done'"
        " AND r.tier IN ('strong', 'potential')",
        (job_id,),
    ):
        cur = past.setdefault(r["candidate_id"], {"stage": None, "tier": None})
        t = cur["tier"]
        if t is None or (TIER_ORDER[r["tier"]], -r["score"]) < (TIER_ORDER[t["tier"]], -t["score"]):
            cur["tier"] = {"tier": r["tier"], "score": r["score"], "job_id": r["job_id"],
                           "job": r["title"]}  # fmt: skip
    in_pipeline = {
        r["candidate_id"]
        for r in db.query("SELECT candidate_id FROM applications WHERE job_id = ?", (job_id,))
    }
    ids = [c for c in past if c not in in_pipeline]
    if not ids:
        return {"job_id": job_id, "items": [], "considered": 0}
    kw, kp = knockout_sql(profile, today)
    rows = db.query(
        "SELECT f.candidate_id, k.classification_json, i.name, c.headline, f.experience_months"
        " FROM candidate_facets f JOIN candidate_classification k ON k.rid = f.rid"
        " JOIN candidates c ON c.id = f.candidate_id"
        " LEFT JOIN candidate_identity i ON i.candidate_id = f.candidate_id"
        f" WHERE f.candidate_id IN (SELECT value FROM json_each(?)) AND {kw}",
        (json.dumps(ids), *kp),
    )
    tax = load_taxonomy()
    year = (today or date.today()).year
    items = []
    for r in rows:
        pre, _ = prescore(profile, json.loads(r["classification_json"]), tax, year)
        if pre < REDISCOVERY_MIN_PRESCORE:
            continue
        p = past[r["candidate_id"]]
        stage = p["stage"]
        items.append(
            {
                "candidate_id": r["candidate_id"],
                "name": None if blind else r["name"],
                "headline": r["headline"],
                "experience_months": r["experience_months"],
                "prescore": pre,
                "past_stage": {k: v for k, v in stage.items() if k != "rank"} if stage else None,
                "past_tier": p["tier"],
            }
        )
    items.sort(key=lambda x: (-x["prescore"], x["candidate_id"]))
    return {"job_id": job_id, "items": items[:limit], "considered": len(ids)}
