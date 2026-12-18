"""Responsible-AI and data-protection endpoints (Section 4): consent and provenance per
candidate, voluntary self-identification, personal-data export, retention, the audit log and
the fairness monitor."""

from __future__ import annotations

import csv
import io
import json
from datetime import date
from typing import Any, Literal

from fastapi import APIRouter, Depends, Query, Response
from pydantic import BaseModel, Field

from .. import audit
from ..errors import EngineError
from ..privacy import data, fairness
from ..state import EngineState
from .deps import engine

router = APIRouter()


class NotFound(EngineError):
    status_code = 404
    code = "not_found"


class InvalidPrivacy(EngineError):
    status_code = 422
    code = "invalid_privacy"


class SelfId(BaseModel):
    gender: Literal["woman", "man", "other", "undisclosed"] | None = None
    age_band: Literal["under_30", "30_44", "45_plus", "undisclosed"] | None = None
    nationality: Literal["local", "other", "undisclosed"] | None = None
    disability: Literal["yes", "no", "undisclosed"] | None = None


class PrivacyBody(BaseModel):
    consent_status: Literal["unknown", "given", "refused", "withdrawn"]
    consent_note: str = Field(default="", max_length=1000)
    hold_until: str | None = None
    self_id: SelfId | None = None


def _candidate(state: EngineState, cid: str) -> dict[str, Any]:
    row = state.db.query_one(
        "SELECT id, consent_status, consent_at, consent_note, hold_until, anonymized_at,"
        " created_at, updated_at FROM candidates WHERE id = ? AND deleted_at IS NULL",
        (cid,),
    )
    if not row:
        raise NotFound("Candidate not found.")
    return row


def _view(state: EngineState, cid: str) -> dict[str, Any]:
    c = _candidate(state, cid)
    sid = state.db.query_one("SELECT * FROM candidate_self_id WHERE candidate_id = ?", (cid,))
    sources = state.db.query(
        "SELECT d.id, d.filename, d.created_at, d.source_ref, s.kind AS source_kind,"
        " s.name AS source_name FROM documents d LEFT JOIN sources s ON s.id = d.source_id"
        " WHERE d.candidate_id = ? ORDER BY d.created_at",
        (cid,),
    )
    for s in sources:
        s["channel"] = s.pop("source_kind") or "upload"
    settings = state.settings()
    return {
        **c,
        "self_id": {k: sid[k] for k in fairness.ATTRIBUTES} if sid else None,
        "sources": sources,
        "retention_months": settings.retention_months,
        "retention_action": settings.retention_action,
    }


@router.get("/candidates/{candidate_id}/privacy")
def get_privacy(candidate_id: str, state: EngineState = Depends(engine)) -> dict[str, Any]:
    return _view(state, candidate_id)


@router.put("/candidates/{candidate_id}/privacy")
def put_privacy(
    candidate_id: str, body: PrivacyBody, state: EngineState = Depends(engine)
) -> dict[str, Any]:
    c = _candidate(state, candidate_id)
    if body.hold_until:
        try:
            date.fromisoformat(body.hold_until)
        except ValueError as exc:
            raise InvalidPrivacy("Hold date must be YYYY-MM-DD.") from exc
    changed_consent = body.consent_status != c["consent_status"]
    state.db.execute(
        "UPDATE candidates SET consent_status = ?, consent_note = ?, hold_until = ?,"
        " consent_at = CASE WHEN ? THEN strftime('%Y-%m-%dT%H:%M:%fZ', 'now') ELSE consent_at END"
        " WHERE id = ?",
        (body.consent_status, body.consent_note.strip() or None, body.hold_until or None,
         int(changed_consent), candidate_id),
    )  # fmt: skip
    if body.self_id is not None:
        values = body.self_id.model_dump()
        if any(values.values()):
            state.db.execute(
                "INSERT INTO candidate_self_id (candidate_id, gender, age_band, nationality,"
                " disability) VALUES (?, ?, ?, ?, ?) ON CONFLICT(candidate_id) DO UPDATE SET"
                " gender = excluded.gender, age_band = excluded.age_band,"
                " nationality = excluded.nationality, disability = excluded.disability,"
                " recorded_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now')",
                (candidate_id, *values.values()),
            )
        else:
            state.db.execute(
                "DELETE FROM candidate_self_id WHERE candidate_id = ?", (candidate_id,)
            )
    # The values of self-identification are never written to the log, only that it changed.
    audit.record(state.db, "candidate.privacy_updated", entity_type="candidate",
                 entity_id=candidate_id,
                 details={"consent": body.consent_status, "consent_changed": changed_consent,
                          "hold_until": body.hold_until,
                          "self_id_changed": body.self_id is not None})  # fmt: skip
    return _view(state, candidate_id)


@router.get("/candidates/{candidate_id}/export.zip")
def export_candidate(candidate_id: str, state: EngineState = Depends(engine)) -> Response:
    _candidate(state, candidate_id)
    blob, name = data.export(state.db, candidate_id)
    return Response(blob, media_type="application/zip",
                    headers={"Content-Disposition": f'attachment; filename="{name}"'})  # fmt: skip


# --- retention ------------------------------------------------------------------------------


@router.get("/privacy/retention")
def retention(state: EngineState = Depends(engine)) -> dict[str, Any]:
    s = state.settings()
    plan = data.due(state.db, s)
    counts = state.db.query_one(
        "SELECT count(*) AS total, sum(anonymized_at IS NOT NULL) AS anonymized,"
        " sum(consent_status = 'given') AS consent_given,"
        " sum(consent_status = 'withdrawn') AS consent_withdrawn,"
        " sum(hold_until IS NOT NULL AND hold_until >= date('now')) AS on_hold"
        " FROM candidates WHERE deleted_at IS NULL"
    )
    return {
        **plan,
        "months": s.retention_months,
        "auto": s.retention_auto,
        "last_run": data.last_run(state.db),
        "counts": {k: v or 0 for k, v in counts.items()},
    }


@router.post("/privacy/retention/apply")
def apply_retention(state: EngineState = Depends(engine)) -> dict[str, Any]:
    return data.apply(state.db, state.settings())


# --- audit log ------------------------------------------------------------------------------


@router.get("/audit")
def audit_log(
    action: str | None = None,
    entity_type: str | None = None,
    entity_id: str | None = None,
    since: str | None = None,
    until: str | None = None,
    limit: int = Query(100, ge=1, le=1000),
    offset: int = Query(0, ge=0),
    state: EngineState = Depends(engine),
) -> dict[str, Any]:
    return audit.entries(state.db, action=action, entity_type=entity_type, entity_id=entity_id,
                         since=since, until=until, limit=limit, offset=offset)  # fmt: skip


@router.get("/audit/verify")
def audit_verify(state: EngineState = Depends(engine)) -> dict[str, Any]:
    return audit.verify(state.db)


@router.get("/audit/export.csv")
def audit_export(
    action: str | None = None,
    since: str | None = None,
    until: str | None = None,
    state: EngineState = Depends(engine),
) -> Response:
    rows = audit.entries(state.db, action=action, since=since, until=until, limit=1_000_000)
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["at", "actor", "action", "entity_type", "entity_id", "details", "hash"])
    for r in rows["items"]:
        w.writerow([r["at"], r["actor"], r["action"], r["entity_type"] or "", r["entity_id"] or "",
                    json_dumps(r["details"]), r["hash"]])  # fmt: skip
    audit.record(state.db, "audit.exported", details={"rows": len(rows["items"])})
    return Response(
        "\ufeff" + buf.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="audit-log.csv"'},
    )


def json_dumps(v: Any) -> str:
    return json.dumps(v, ensure_ascii=False, sort_keys=True)


# --- fairness -------------------------------------------------------------------------------


@router.get("/fairness")
def fairness_overview(
    outcome: Literal["advanced", "ai_tier"] = "advanced", state: EngineState = Depends(engine)
) -> dict[str, Any]:
    return {"items": fairness.overview(state.db, outcome), "threshold": fairness.FOUR_FIFTHS,
            "min_group": fairness.MIN_GROUP}  # fmt: skip


@router.get("/fairness/jobs/{job_id}")
def fairness_job(
    job_id: str,
    outcome: Literal["advanced", "ai_tier"] = "advanced",
    state: EngineState = Depends(engine),
) -> dict[str, Any]:
    if not state.db.query_one("SELECT 1 AS ok FROM job_profiles WHERE id = ?", (job_id,)):
        raise NotFound("Job not found.")
    reports = [fairness.report(state.db, job_id, a, outcome) for a in fairness.ATTRIBUTES]
    audit.record(state.db, "fairness.viewed", entity_type="job", entity_id=job_id,
                 details={"outcome": outcome})  # fmt: skip
    return {"items": reports, "snapshots": fairness.snapshots(state.db, job_id)}


@router.post("/fairness/jobs/{job_id}/snapshot")
def fairness_snapshot(job_id: str, state: EngineState = Depends(engine)) -> dict[str, Any]:
    snap = fairness.snapshot(state.db, job_id)
    audit.record(state.db, "fairness.snapshot", entity_type="job", entity_id=job_id)
    return {"id": snap["id"], "snapshots": fairness.snapshots(state.db, job_id)}
