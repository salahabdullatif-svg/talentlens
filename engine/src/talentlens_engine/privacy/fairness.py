"""Fairness monitor (Section 4): outcomes compared across optionally self-declared groups.

Inputs are counts only. Groups come from `candidate_self_id`, which nothing else in the
engine reads. For one job and one attribute it reports, per group, how many people there are
and how many reached the outcome, the selection rate and the impact ratio against the group
with the highest rate. A ratio under 0.8 (the "four-fifths rule") is a warning to look
closer, not proof of bias, and never changes a score or a decision. Groups smaller than
MIN_GROUP are reported but not compared, so a handful of people cannot raise or hide a flag.
"""

from __future__ import annotations

import json
from typing import Any, Literal

from ulid import ULID

from ..db.database import Database

ATTRIBUTES = ("gender", "age_band", "nationality", "disability")
GROUPS = {
    "gender": ("woman", "man", "other"),
    "age_band": ("under_30", "30_44", "45_plus"),
    "nationality": ("local", "other"),
    "disability": ("yes", "no"),
}
Outcome = Literal["advanced", "ai_tier"]
FOUR_FIFTHS = 0.8
MIN_GROUP = 5
ADVANCED = ("shortlisted", "interview", "offer", "hired")


def _population(db: Database, job_id: str, outcome: Outcome) -> list[dict[str, Any]]:
    """One row per person considered for the job: selected (0/1) and score if any."""
    if outcome == "advanced":
        # Anyone who ever reached the shortlist or later counts as advanced, even if later
        # rejected: the question is who got through the screening decisions.
        return db.query(
            "SELECT a.candidate_id, (a.stage IN ('shortlisted','interview','offer','hired')"
            "  OR EXISTS (SELECT 1 FROM stage_events e WHERE e.application_id = a.id"
            "  AND e.to_stage IN ('shortlisted','interview','offer','hired'))) AS selected,"
            " NULL AS score FROM applications a WHERE a.job_id = ?",
            (job_id,),
        )
    run = db.query_one(
        "SELECT id FROM match_runs WHERE job_id = ? AND kind = 'rank' AND status != 'running'"
        " ORDER BY started_at DESC LIMIT 1",
        (job_id,),
    )
    if not run:
        return []
    return db.query(
        "SELECT candidate_id, (tier IN ('strong', 'potential')) AS selected,"
        " coalesce(score, prescore) AS score FROM match_results WHERE run_id = ?",
        (run["id"],),
    )


def report(db: Database, job_id: str, attribute: str, outcome: Outcome = "advanced") -> dict:
    if attribute not in ATTRIBUTES:
        raise ValueError(attribute)
    pop = _population(db, job_id, outcome)
    declared = {
        r["candidate_id"]: r[attribute]
        for r in db.query(
            f"SELECT candidate_id, {attribute} FROM candidate_self_id"  # noqa: S608 - allow-listed
            " WHERE candidate_id IN (SELECT value FROM json_each(?))",
            (json.dumps([p["candidate_id"] for p in pop]),),
        )
    }
    groups: dict[str, dict[str, Any]] = {
        g: {"group": g, "n": 0, "selected": 0, "scores": []} for g in GROUPS[attribute]
    }
    undeclared = 0
    for p in pop:
        g = declared.get(p["candidate_id"])
        if g not in groups:
            undeclared += 1
            continue
        groups[g]["n"] += 1
        groups[g]["selected"] += int(bool(p["selected"]))
        if p["score"] is not None:
            groups[g]["scores"].append(float(p["score"]))
    rows = []
    for g in groups.values():
        scores = g.pop("scores")
        g["rate"] = g["selected"] / g["n"] if g["n"] else None
        g["mean_score"] = round(sum(scores) / len(scores), 1) if scores else None
        g["comparable"] = g["n"] >= MIN_GROUP
        rows.append(g)
    comparable = [g for g in rows if g["comparable"] and g["rate"] is not None]
    best = max((g["rate"] for g in comparable), default=None)
    flagged = []
    for g in rows:
        if g in comparable and best:
            g["impact_ratio"] = round(g["rate"] / best, 3)
            g["below_four_fifths"] = g["impact_ratio"] < FOUR_FIFTHS
            if g["below_four_fifths"]:
                flagged.append(g["group"])
        else:
            g["impact_ratio"] = None
            g["below_four_fifths"] = False
    if len(comparable) < 2:
        status = "insufficient"
    elif best == 0:
        status = "insufficient"  # nobody selected yet: nothing to compare
    else:
        status = "warning" if flagged else "ok"
    return {
        "job_id": job_id,
        "attribute": attribute,
        "outcome": outcome,
        "population": len(pop),
        "declared": len(pop) - undeclared,
        "undeclared": undeclared,
        "groups": rows,
        "flagged": flagged,
        "status": status,
        "threshold": FOUR_FIFTHS,
        "min_group": MIN_GROUP,
    }


def overview(db: Database, outcome: Outcome = "advanced") -> list[dict[str, Any]]:
    out = []
    for j in db.query("SELECT id, title FROM job_profiles WHERE status != 'draft' ORDER BY title"):
        reps = [report(db, j["id"], a, outcome) for a in ATTRIBUTES]
        worst = (
            "warning" if any(r["status"] == "warning" for r in reps)
            else "ok" if any(r["status"] == "ok" for r in reps)
            else "insufficient"
        )  # fmt: skip
        out.append({
            "job_id": j["id"], "title": j["title"], "status": worst,
            "population": reps[0]["population"], "declared": reps[0]["declared"],
            "flags": [{"attribute": r["attribute"], "groups": r["flagged"]}
                      for r in reps if r["flagged"]],
        })  # fmt: skip
    return out


def snapshot(db: Database, job_id: str) -> dict[str, Any]:
    reps = {
        f"{a}:{o}": report(db, job_id, a, o) for a in ATTRIBUTES for o in ("advanced", "ai_tier")
    }  # type: ignore[arg-type]
    sid = str(ULID())
    db.execute(
        "INSERT INTO fairness_reports (id, job_id, report_json) VALUES (?, ?, ?)",
        (sid, job_id, json.dumps(reps)),
    )
    return {"id": sid, "reports": reps}


def snapshots(db: Database, job_id: str, limit: int = 20) -> list[dict[str, Any]]:
    rows = db.query(
        "SELECT id, created_at, report_json FROM fairness_reports WHERE job_id = ?"
        " ORDER BY created_at DESC LIMIT ?",
        (job_id, limit),
    )
    out = []
    for r in rows:
        reps = json.loads(r["report_json"])
        out.append({"id": r["id"], "created_at": r["created_at"],
                    "flags": sorted({k for k, v in reps.items() if v["status"] == "warning"})})  # fmt: skip
    return out
