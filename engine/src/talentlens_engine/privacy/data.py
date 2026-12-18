"""Data-subject rights and retention (Section 4): erasure, anonymization, export, retention.

- **Erase** removes everything about a person: identity, files, every profile version, AI
  answers and caches, pipeline history, notes, emails, kits, assistant threads, search index.
  The audit log keeps only the candidate id and the action.
- **Anonymize** keeps what makes the archive useful for statistics (role titles, years,
  skills, languages, scores and tiers, the decision log's stages) and removes identity, the
  original files, contact details, employers, institutions, free text, quotes and every AI
  output that could quote the CV. The person can no longer be identified from the record.
- **Export** packs what TalentLens holds about one person (JSON plus the original files).
- **Retention** finds records whose last activity is older than the retention period (or
  whose consent was withdrawn) and anonymizes or erases them, skipping people in an active
  pipeline and records on legal hold.
"""

from __future__ import annotations

import io
import json
import zipfile
from datetime import UTC, date, datetime, timedelta
from typing import Any

from .. import audit
from ..db.database import Database
from ..search.index import index_candidate, remove_candidate
from ..settings_store import AppSettings

OPEN_STAGES = ("new", "screened", "shortlisted", "interview", "offer")


def _now() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


# --- shared purge ---------------------------------------------------------------------------


def _purge_outputs(conn: Any, cid: str, name: str | None) -> None:
    """AI outputs, caches, feedback and free-text records that can quote or name the person."""
    versions = "SELECT id FROM candidate_versions WHERE candidate_id = ?"
    conn.execute(f"DELETE FROM corrections WHERE version_id IN ({versions})", (cid,))
    for table in ("candidate_versions", "candidate_cards", "match_results", "interview_kits"):
        conn.execute(
            f"DELETE FROM ai_cache WHERE run_id IN (SELECT ai_run_id FROM {table}"
            " WHERE candidate_id = ? AND ai_run_id IS NOT NULL)",
            (cid,),
        )
    conn.execute(
        "DELETE FROM ai_cache WHERE run_id IN (SELECT j.value FROM pairwise_results p,"
        " json_each(p.ai_run_ids_json) j WHERE (p.a_id = ? OR p.b_id = ?)"
        " AND p.ai_run_ids_json IS NOT NULL)",
        (cid, cid),
    )
    memos = "SELECT m.id FROM decision_memos m, json_each(m.candidate_ids_json) c WHERE c.value = ?"
    conn.execute(
        f"DELETE FROM ai_cache WHERE run_id IN (SELECT ai_run_id FROM decision_memos"
        f" WHERE id IN ({memos}) AND ai_run_id IS NOT NULL)",
        (cid,),
    )
    conn.execute(
        "DELETE FROM ai_feedback WHERE"
        " (target_type = 'card' AND target_id IN (SELECT id FROM candidate_cards WHERE candidate_id = ?))"
        f" OR (target_type = 'extraction' AND target_id IN ({versions}))"
        " OR (target_type = 'match' AND target_id LIKE ?)"
        " OR (target_type = 'kit' AND target_id IN (SELECT id FROM interview_kits WHERE candidate_id = ?))"
        f" OR (target_type = 'memo' AND target_id IN ({memos}))"
        " OR (target_type = 'pairwise' AND target_id IN (SELECT id FROM pairwise_results"
        "     WHERE a_id = ? OR b_id = ?))",
        (cid, cid, f"%:{cid}", cid, cid, cid, cid),
    )
    conn.execute(f"DELETE FROM decision_memos WHERE id IN ({memos})", (cid,))
    conn.execute("DELETE FROM pairwise_results WHERE a_id = ? OR b_id = ?", (cid, cid))
    conn.execute("DELETE FROM candidate_cards WHERE candidate_id = ?", (cid,))
    conn.execute("DELETE FROM interview_kits WHERE candidate_id = ?", (cid,))  # scorecards cascade
    conn.execute("DELETE FROM notes WHERE candidate_id = ?", (cid,))
    conn.execute("DELETE FROM reminders WHERE candidate_id = ?", (cid,))
    conn.execute("DELETE FROM emails WHERE candidate_id = ?", (cid,))
    conn.execute("DELETE FROM review_items WHERE candidate_id = ? OR other_candidate_id = ?",
                 (cid, cid))  # fmt: skip
    from ..workflow import assistant

    assistant.erase_candidate(conn, cid, name)
    ids = [r[0] for r in conn.execute("SELECT id FROM documents WHERE candidate_id = ?", (cid,))]
    for doc_id in ids:
        conn.execute("DELETE FROM document_blobs WHERE document_id = ?", (doc_id,))
    conn.execute(
        "DELETE FROM documents WHERE candidate_id = ? OR duplicate_of IN"
        " (SELECT id FROM documents WHERE candidate_id = ?)",
        (cid, cid),
    )


def _name(conn: Any, cid: str) -> str | None:
    row = conn.execute(
        "SELECT name FROM candidate_identity WHERE candidate_id = ?", (cid,)
    ).fetchone()
    return row[0] if row else None


def erase(db: Database, cid: str, *, reason: str = "request") -> None:
    with db.transaction() as conn:
        _purge_outputs(conn, cid, _name(conn, cid))
        remove_candidate(conn, cid)
        conn.execute("DELETE FROM candidates WHERE id = ?", (cid,))  # the rest cascades
    audit.record(db, "candidate.erased", entity_type="candidate", entity_id=cid,
                 details={"reason": reason})  # fmt: skip


# --- anonymization --------------------------------------------------------------------------


def anonymous_profile(profile: dict[str, Any]) -> dict[str, Any]:
    """Keep role titles, industries, countries, dates, skills, languages and derived metrics;
    drop everything that can point at a person or quote the CV."""
    p = dict(profile)
    for k in ("city", "mobility", "work_authorization", "availability", "expected_salary"):
        p[k] = None
    for k in ("projects", "awards", "publications", "volunteering", "notes"):
        p[k] = []
    p["experiences"] = [
        {**e, "employer": None, "city": None, "responsibilities": [], "achievements": [],
         "evidence": "", "span": None}
        for e in profile.get("experiences", [])
    ]  # fmt: skip
    p["education"] = [
        {**e, "institution": None, "start": None, "end": None, "grade": None, "evidence": "",
         "span": None}
        for e in profile.get("education", [])
    ]  # fmt: skip
    for key in ("skills", "languages", "certifications"):
        p[key] = [{**x, "evidence": "", "span": None} for x in profile.get(key, [])]
    p["certifications"] = [{**x, "issuer": None} for x in p["certifications"]]
    return p


def _strip_result(result_json: str | None) -> str | None:
    """Match results keep criterion scores; rationales and quotes go."""
    if not result_json:
        return result_json
    r = json.loads(result_json)
    for c in (r.get("criteria") or {}).values():
        c["rationale"] = ""
        c["evidence"] = []
    for k in ("recommendation", "notes", "verify", "transferable_skills"):
        if k in r:
            r[k] = "" if isinstance(r[k], str) else []
    return json.dumps(r, ensure_ascii=False)


def anonymize(db: Database, cid: str, *, reason: str = "retention") -> None:
    with db.transaction() as conn:
        row = conn.execute(
            "SELECT current_version_id, anonymized_at FROM candidates WHERE id = ?", (cid,)
        ).fetchone()
        if not row or row["anonymized_at"]:
            return
        name = _name(conn, cid)
        current = conn.execute(
            "SELECT profile_json FROM candidate_versions WHERE id = ?", (row["current_version_id"],)
        ).fetchone()
        _purge_outputs(conn, cid, name)
        conn.execute("DELETE FROM candidate_identity WHERE candidate_id = ?", (cid,))
        conn.execute("DELETE FROM candidate_keys WHERE candidate_id = ?", (cid,))
        conn.execute("DELETE FROM candidate_self_id WHERE candidate_id = ?", (cid,))
        conn.execute("DELETE FROM candidate_tags WHERE candidate_id = ?", (cid,))
        conn.execute("DELETE FROM pool_members WHERE candidate_id = ?", (cid,))
        conn.execute(
            "DELETE FROM candidate_versions WHERE candidate_id = ? AND id != ?",
            (cid, row["current_version_id"]),
        )
        if current:
            conn.execute(
                "UPDATE candidate_versions SET profile_json = ?, document_id = NULL,"
                " diff_json = '[]', ai_run_id = NULL WHERE id = ?",
                (json.dumps(anonymous_profile(json.loads(current["profile_json"])),
                            ensure_ascii=False), row["current_version_id"]),
            )  # fmt: skip
        for r in conn.execute(
            "SELECT run_id, result_json FROM match_results WHERE candidate_id = ?", (cid,)
        ).fetchall():
            conn.execute(
                "UPDATE match_results SET result_json = ?, ai_run_id = NULL"
                " WHERE run_id = ? AND candidate_id = ?",
                (_strip_result(r["result_json"]), r["run_id"], cid),
            )
        conn.execute(
            "UPDATE candidates SET city = NULL, consent_note = NULL, anonymized_at = ?,"
            " updated_at = updated_at WHERE id = ?",
            (_now(), cid),
        )
        index_candidate(conn, cid)
    audit.record(db, "candidate.anonymized", entity_type="candidate", entity_id=cid,
                 details={"reason": reason})  # fmt: skip


# --- export ---------------------------------------------------------------------------------


def _rows(db: Database, sql: str, params: tuple) -> list[dict[str, Any]]:
    out = []
    for r in db.query(sql, params):
        for k in list(r):
            if k.endswith("_json") and isinstance(r[k], str):
                try:
                    r[k[:-5]] = json.loads(r.pop(k))
                except ValueError:
                    pass
        out.append(r)
    return out


def export(db: Database, cid: str) -> tuple[bytes, str]:
    """Everything held about one person, as a ZIP: data.json and the original files."""
    c = db.query_one("SELECT * FROM candidates WHERE id = ?", (cid,))
    if not c:
        raise LookupError(cid)
    data: dict[str, Any] = {
        "exported_at": _now(),
        "format": "TalentLens personal data export v1",
        "candidate": c,
        "identity": (_rows(db, "SELECT * FROM candidate_identity WHERE candidate_id = ?", (cid,))
                     or [None])[0],
        "self_identification": (_rows(db, "SELECT * FROM candidate_self_id WHERE candidate_id = ?",
                                       (cid,)) or [None])[0],
        "profile_versions": _rows(db, "SELECT id, version, origin, model, prompt_version,"
                                  " profile_json, created_at FROM candidate_versions"
                                  " WHERE candidate_id = ? ORDER BY version", (cid,)),
        "documents": _rows(db, "SELECT id, filename, file_type, size_bytes, source_id,"
                           " source_ref, status, created_at FROM documents WHERE candidate_id = ?",
                           (cid,)),
        "applications": _rows(db, "SELECT a.*, j.title FROM applications a JOIN job_profiles j"
                              " ON j.id = a.job_id WHERE a.candidate_id = ?", (cid,)),
        "decisions": _rows(db, "SELECT * FROM stage_events WHERE candidate_id = ?"
                           " ORDER BY created_at", (cid,)),
        "match_results": _rows(db, "SELECT r.run_id, j.title, r.prescore, r.score, r.tier,"
                               " r.hidden_gem, r.result_json, r.updated_at FROM match_results r"
                               " JOIN match_runs m ON m.id = r.run_id JOIN job_profiles j"
                               " ON j.id = m.job_id WHERE r.candidate_id = ?", (cid,)),
        "intelligence_cards": _rows(db, "SELECT * FROM candidate_cards WHERE candidate_id = ?",
                                    (cid,)),
        "notes": _rows(db, "SELECT * FROM notes WHERE candidate_id = ?", (cid,)),
        "reminders": _rows(db, "SELECT * FROM reminders WHERE candidate_id = ?", (cid,)),
        "emails": _rows(db, "SELECT * FROM emails WHERE candidate_id = ?", (cid,)),
        "interview_kits": _rows(db, "SELECT * FROM interview_kits WHERE candidate_id = ?", (cid,)),
        "scorecards": _rows(db, "SELECT * FROM scorecards WHERE candidate_id = ?", (cid,)),
        "tags": [r["name"] for r in db.query(
            "SELECT t.name FROM candidate_tags ct JOIN tags t ON t.id = ct.tag_id"
            " WHERE ct.candidate_id = ?", (cid,))],
        "audit": _rows(db, "SELECT at, actor, action, details_json FROM audit_log"
                       " WHERE entity_type = 'candidate' AND entity_id = ? ORDER BY rowid", (cid,)),
    }  # fmt: skip
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("data.json", json.dumps(data, ensure_ascii=False, indent=2, default=str))
        for d in db.query(
            "SELECT d.id, d.filename, b.data FROM documents d JOIN document_blobs b"
            " ON b.document_id = d.id WHERE d.candidate_id = ?",
            (cid,),
        ):
            z.writestr(f"files/{d['id'][:8]}-{d['filename']}", d["data"])
        z.writestr(
            "README.txt",
            "Personal data held by TalentLens about one candidate.\n"
            "data.json: identity, profile versions, applications and decisions with reasons,\n"
            "scores and their criteria, notes, emails, interview kits and scorecards, and the\n"
            "audit entries about this record. files/: the original CV files as received.\n",
        )
    audit.record(db, "candidate.exported", entity_type="candidate", entity_id=cid)
    return buf.getvalue(), f"candidate-{cid[:8]}-data.zip"


# --- retention ------------------------------------------------------------------------------


def due(db: Database, settings: AppSettings, today: date | None = None) -> dict[str, Any]:
    """Who the retention policy would act on now, and who is kept and why."""
    today = today or datetime.now(UTC).date()
    cutoff = (today - timedelta(days=round(settings.retention_months * 30.44))).isoformat()
    rows = db.query(
        "SELECT c.id, c.headline, c.consent_status, c.hold_until, c.created_at,"
        " max(c.updated_at,"
        "     coalesce((SELECT max(created_at) FROM stage_events e WHERE e.candidate_id = c.id), ''),"
        "     coalesce((SELECT max(updated_at) FROM notes n WHERE n.candidate_id = c.id), ''),"
        "     coalesce((SELECT max(created_at) FROM emails m WHERE m.candidate_id = c.id), ''),"
        "     coalesce((SELECT max(created_at) FROM documents d WHERE d.candidate_id = c.id), '')"
        " ) AS last_activity,"
        " EXISTS (SELECT 1 FROM applications a JOIN job_profiles j ON j.id = a.job_id"
        f"   WHERE a.candidate_id = c.id AND j.status != 'closed' AND a.stage IN {OPEN_STAGES})"
        "   AS in_process"
        " FROM candidates c WHERE c.deleted_at IS NULL AND c.anonymized_at IS NULL"
    )
    act, kept = [], {"in_process": 0, "hold": 0}
    for r in rows:
        withdrawn = r["consent_status"] == "withdrawn"
        expired = r["last_activity"] < cutoff
        if not (withdrawn or expired):
            continue
        if r["hold_until"] and r["hold_until"] >= today.isoformat():
            kept["hold"] += 1
            continue
        if r["in_process"] and not withdrawn:
            kept["in_process"] += 1
            continue
        act.append({"candidate_id": r["id"], "headline": r["headline"],
                    "last_activity": r["last_activity"],
                    "reason": "consent_withdrawn" if withdrawn else "retention_expired"})  # fmt: skip
    return {"cutoff": cutoff, "action": settings.retention_action, "items": act, "kept": kept}


def apply(db: Database, settings: AppSettings, today: date | None = None) -> dict[str, Any]:
    plan = due(db, settings, today)
    done = 0
    for item in plan["items"]:
        # Withdrawn consent is a request to stop processing: always erased.
        if item["reason"] == "consent_withdrawn" or settings.retention_action == "delete":
            erase(db, item["candidate_id"], reason=item["reason"])
        else:
            anonymize(db, item["candidate_id"], reason=item["reason"])
        done += 1
    db.execute(
        "INSERT INTO settings(key, value_json) VALUES ('retention_last_run', ?)"
        " ON CONFLICT(key) DO UPDATE SET value_json = excluded.value_json",
        (json.dumps({"at": _now(), "processed": done, "kept": plan["kept"]}),),
    )
    audit.record(db, "retention.applied", details={"processed": done, "kept": plan["kept"],
                                                    "action": settings.retention_action})  # fmt: skip
    return {**plan, "processed": done}


def last_run(db: Database) -> dict[str, Any] | None:
    row = db.query_one("SELECT value_json FROM settings WHERE key = 'retention_last_run'")
    return json.loads(row["value_json"]) if row else None
