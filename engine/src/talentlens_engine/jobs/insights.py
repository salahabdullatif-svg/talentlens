"""Gap analysis and talent-pool intelligence (Section 3.8). Everything here is counted in code
from the local index and stored evaluations: no AI call, no data leaves the machine.

- `gap_heatmap`: how well the pool covers each criterion of a job (well covered / scarce / absent).
- `pool_analytics`: skills inventory, experience, seniority pyramid, geography, education,
  languages, and which intake channel brings candidates who end up as good matches.
- `recommendations`: hire externally, train the closest candidate, or redefine the role.
- `skills_trend`: skills rising in recent CVs next to the skills the open jobs ask for.
"""

from __future__ import annotations

import json
from datetime import date, timedelta
from typing import Any

from ..db.database import Database
from ..search.engine import filter_sql
from ..taxonomy import load_taxonomy
from ..taxonomy.classify import EDUCATION_RANK, SENIORITY_LABELS
from . import store
from .match import _count, _pool_sql, market_check
from .profile import JobProfile

WELL_COVERED = 10  # people who meet a criterion; fewer is scarce, none is absent
AI_WELL_COVERED = 5  # among those the AI evaluated (score 3+), for criteria without a check
HIRE_EXTERNALLY_MIN = 3  # meet every must-have: the market has them
TREND_DAYS = 180

EXPERIENCE_BUCKETS = [(0, 2), (3, 5), (6, 10), (11, 15), (16, None)]
_EDU_NAMES = {}
for _name, _rank in EDUCATION_RANK.items():
    _EDU_NAMES.setdefault(_rank, _name)


def level(n: int, well: int) -> str:
    return "absent" if n == 0 else "scarce" if n < well else "well_covered"


def _latest_rank_run(db: Database, job_id: str, version_id: str) -> str | None:
    row = db.query_one(
        "SELECT id FROM match_runs WHERE job_id = ? AND job_version_id = ? AND kind = 'rank'"
        " AND status = 'done' AND deep = 1 ORDER BY started_at DESC LIMIT 1",
        (job_id, version_id),
    )
    return row["id"] if row else None


# --- gap heatmap ---------------------------------------------------------------------------


def gap_heatmap(db: Database, job_id: str, pool_id: str | None = None) -> dict[str, Any]:
    job = store.get_job(db, job_id)
    profile = JobProfile.model_validate(job["profile"])
    tax = load_taxonomy()
    pw, pp = _pool_sql(pool_id)
    pool = _count(db, pw, pp)
    run_id = _latest_rank_run(db, job_id, job["current_version_id"])
    ai: dict[str, int] = {}
    evaluated = 0
    if run_id:
        rows = db.query(
            "SELECT result_json FROM match_results WHERE run_id = ? AND status = 'done'", (run_id,)
        )
        evaluated = len(rows)
        for r in rows:
            for cid, s in json.loads(r["result_json"])["criteria"].items():
                if not s["insufficient_evidence"] and s["score"] >= 3:
                    ai[cid] = ai.get(cid, 0) + 1
    cells = []
    for c in profile.criteria:
        cell: dict[str, Any] = {"criterion_id": c.id, "label": c.label, "weight": c.weight,
                                "must_have": c.must_have, "kind": c.kind}  # fmt: skip
        if c.check:
            w, p = filter_sql(c.check, tax)
            n = _count(db, f"{pw} AND ({w})", [*pp, *p])
            cell.update(source="index", meet=n, of=pool, share=round(n / pool, 4) if pool else 0.0,
                        level=level(n, WELL_COVERED))  # fmt: skip
        elif run_id:
            n = ai.get(c.id, 0)
            cell.update(source="ai", meet=n, of=evaluated,
                        share=round(n / evaluated, 4) if evaluated else 0.0,
                        level=level(n, AI_WELL_COVERED))  # fmt: skip
        else:
            cell.update(source="none", meet=None, of=None, share=None, level="unknown")
        cells.append(cell)
    return {"job_id": job_id, "title": profile.title, "pool": pool, "run_id": run_id,
            "evaluated": evaluated, "cells": cells}  # fmt: skip


def heatmap_overview(db: Database, pool_id: str | None = None) -> list[dict[str, Any]]:
    """Every open job, with its criteria's coverage."""
    jobs = db.query(
        "SELECT id FROM job_profiles WHERE deleted_at IS NULL AND status = 'open'"
        " ORDER BY updated_at DESC"
    )
    return [gap_heatmap(db, j["id"], pool_id) for j in jobs]


# --- pool analytics ------------------------------------------------------------------------


def _channel_sql() -> str:
    """Intake channel of a candidate: the source of their first document, else how they were
    entered (a row of a table or a manual entry leaves no document)."""
    return (
        "COALESCE((SELECT CASE WHEN s.kind IS NOT NULL THEN s.kind ELSE 'upload' END"
        " FROM documents d LEFT JOIN sources s ON s.id = d.source_id"
        " WHERE d.candidate_id = f.candidate_id ORDER BY d.created_at LIMIT 1), 'no_file')"
    )


def pool_analytics(db: Database, pool_id: str | None = None, lang: str = "en") -> dict[str, Any]:
    tax = load_taxonomy()
    lang = "ar" if lang == "ar" else "en"
    pw, pp = _pool_sql(pool_id)
    total = _count(db, pw, pp)

    def values(kind: str, limit: int) -> list[tuple[str, int]]:
        rows = db.query(
            "SELECT v.value, count(*) AS n FROM candidate_facet_values v"
            " JOIN candidate_facets f ON f.candidate_id = v.candidate_id"
            f" WHERE v.kind = ? AND {pw} GROUP BY v.value ORDER BY n DESC, v.value LIMIT ?",
            (kind, *pp, limit),
        )
        return [(r["value"], r["n"]) for r in rows]

    def label(table: dict[str, dict], key: str) -> str:
        e = table.get(key) or {}
        return e.get(lang) or e.get("en") or key

    skills = [{"id": k, "label": label(tax.skills, k), "count": n,
               "group": (tax.skills.get(k) or {}).get("group")} for k, n in values("skill", 30)]  # fmt: skip
    languages = [{"id": k, "label": label(tax.languages, k), "count": n}
                 for k, n in values("language", 12)]  # fmt: skip
    experience = []
    for lo, hi in EXPERIENCE_BUCKETS:
        cond = f"f.experience_months >= {lo * 12}" + (
            f" AND f.experience_months < {(hi + 1) * 12}" if hi is not None else ""
        )
        experience.append({"from": lo, "to": hi, "count": _count(db, f"{pw} AND {cond}", pp)})
    grouped = lambda col: db.query(  # noqa: E731
        f"SELECT {col} AS k, count(*) AS n FROM candidate_facets f WHERE {pw} GROUP BY {col}",
        tuple(pp),
    )
    seniority = {r["k"]: r["n"] for r in grouped("f.seniority")}
    education = {r["k"]: r["n"] for r in grouped("f.education")}
    countries = sorted(grouped("f.current_country"), key=lambda r: (-r["n"], r["k"] or "~"))
    channel = _channel_sql()
    sources = db.query(
        f"SELECT {channel} AS channel, count(*) AS n,"
        " sum(EXISTS (SELECT 1 FROM match_results r WHERE r.candidate_id = f.candidate_id"
        "   AND r.status = 'done')) AS evaluated,"
        " sum(EXISTS (SELECT 1 FROM match_results r WHERE r.candidate_id = f.candidate_id"
        "   AND r.status = 'done' AND r.tier IN ('strong', 'potential'))) AS good"
        f" FROM candidate_facets f WHERE {pw} GROUP BY channel ORDER BY n DESC",
        tuple(pp),
    )
    return {
        "total": total,
        "skills": skills,
        "experience": experience,
        "seniority": [
            {"level": i, "id": name, "count": seniority.get(i, 0)}
            for i, name in enumerate(SENIORITY_LABELS)
        ],  # fmt: skip
        "education": [
            {"level": i, "id": _EDU_NAMES.get(i, str(i)), "count": education.get(i, 0)}
            for i in sorted(set(EDUCATION_RANK.values()))
        ],  # fmt: skip
        "geography": [
            {
                "id": r["k"],
                "label": label(tax.countries, r["k"]) if r["k"] else None,
                "count": r["n"],
            }
            for r in countries[:12]
        ],  # fmt: skip
        "languages": languages,
        "sources": [
            {
                "channel": r["channel"],
                "count": r["n"],
                "evaluated": r["evaluated"] or 0,
                "good_matches": r["good"] or 0,
                "good_rate": round((r["good"] or 0) / r["evaluated"], 3)
                if r["evaluated"]
                else None,
            }  # fmt: skip
            for r in sources
        ],
    }


# --- strategic recommendations ---------------------------------------------------------------


def recommendations(
    db: Database, job_id: str, *, blind: bool, pool_id: str | None = None
) -> dict[str, Any]:
    """Options in the order code thinks fit best. The recruiter decides."""
    job = store.get_job(db, job_id)
    profile = JobProfile.model_validate(job["profile"])
    market = market_check(db, profile, pool_id)
    run_id = _latest_rank_run(db, job_id, job["current_version_id"])
    tiers: dict[str, int] = {}
    closest = None
    if run_id:
        for r in db.query(
            "SELECT tier, count(*) AS n FROM match_results WHERE run_id = ? AND status = 'done'"
            " GROUP BY tier",
            (run_id,),
        ):
            tiers[r["tier"]] = r["n"]
        row = db.query_one(
            "SELECT r.candidate_id, r.score, r.tier, r.result_json, i.name FROM match_results r"
            " LEFT JOIN candidate_identity i ON i.candidate_id = r.candidate_id"
            " WHERE r.run_id = ? AND r.status = 'done' AND r.tier IN ('stretch', 'potential')"
            " ORDER BY (r.tier = 'stretch') DESC, r.score DESC LIMIT 1",
            (run_id,),
        )
        if row:
            res = json.loads(row["result_json"])
            labels = {c.id: c.label for c in profile.criteria}
            trainable = {c.id for c in profile.criteria if c.trainable}
            gaps = (
                [g for g in res["gaps"] if g in trainable] or res["trainable_gaps"] or res["gaps"]
            )
            closest = {
                "candidate_id": row["candidate_id"],
                "name": None if blind else row["name"],
                "score": row["score"],
                "tier": row["tier"],
                "gaps": [{"criterion_id": g, "label": labels.get(g, g)} for g in gaps],
            }
    strong = tiers.get("strong", 0)
    options = []
    if market["meet_all"] >= HIRE_EXTERNALLY_MIN or strong >= HIRE_EXTERNALLY_MIN:
        options.append({"kind": "hire_externally", "meet_all": market["meet_all"],
                        "strong": strong})  # fmt: skip
    if closest and closest["gaps"]:
        options.append({"kind": "train", "candidate": closest})
    if market["suggestion"]:
        s = market["suggestion"]
        options.append({"kind": "redefine_role", "criterion_id": s["criterion_id"],
                        "label": s["label"], "from": market["meet_all"], "to": s["relaxed_total"]})  # fmt: skip
    for soft in market["softer"]:
        if soft["total"] > market["meet_all"]:
            options.append({"kind": "redefine_role", "criterion_id": soft["criterion_id"],
                            "label": next(c.label for c in profile.criteria
                                          if c.id == soft["criterion_id"]),
                            "years_from": soft["from"], "years_to": soft["to"],
                            "from": market["meet_all"], "to": soft["total"]})  # fmt: skip
    if not options:
        options.append({"kind": "hire_externally", "meet_all": market["meet_all"],
                        "strong": strong, "note": "no_internal_option"})  # fmt: skip
    return {"job_id": job_id, "title": profile.title, "pool": market["pool"],
            "meet_all": market["meet_all"], "run_id": run_id, "tiers": tiers,
            "options": options}  # fmt: skip


# --- skills trend radar ----------------------------------------------------------------------


def skills_trend(
    db: Database, today: date | None = None, days: int = TREND_DAYS, lang: str = "en",
    limit: int = 10,
) -> dict[str, Any]:  # fmt: skip
    """Share of CVs mentioning each skill: added in the last `days` vs before, next to how many
    open jobs ask for it."""
    tax = load_taxonomy()
    lang = "ar" if lang == "ar" else "en"
    cutoff = ((today or date.today()) - timedelta(days=days)).isoformat()
    sizes = db.query_one(
        "SELECT sum(c.created_at >= ?) AS recent, sum(c.created_at < ?) AS earlier"
        " FROM candidate_facets f JOIN candidates c ON c.id = f.candidate_id",
        (cutoff, cutoff),
    )
    recent_n, earlier_n = sizes["recent"] or 0, sizes["earlier"] or 0
    counts = db.query(
        "SELECT v.value, sum(c.created_at >= ?) AS recent, sum(c.created_at < ?) AS earlier"
        " FROM candidate_facet_values v JOIN candidates c ON c.id = v.candidate_id"
        " WHERE v.kind = 'skill' GROUP BY v.value",
        (cutoff, cutoff),
    )
    demand: dict[str, int] = {}
    for j in db.query(
        "SELECT v.profile_json FROM job_profiles j JOIN job_versions v ON v.id = j.current_version_id"
        " WHERE j.deleted_at IS NULL AND j.status = 'open'"
    ):
        p = JobProfile.model_validate_json(j["profile_json"])
        asked = set()
        for c in p.criteria:
            if c.check:
                asked |= set(c.check.skills_all) | set(c.check.skills_any)
        for s in asked:
            demand[s] = demand.get(s, 0) + 1
    rows = []
    for r in counts:
        rs = (r["recent"] or 0) / recent_n if recent_n else 0.0
        es = (r["earlier"] or 0) / earlier_n if earlier_n else 0.0
        rows.append({"id": r["value"], "label": (tax.skills.get(r["value"]) or {}).get(lang)
                     or r["value"], "recent_share": round(rs, 4), "earlier_share": round(es, 4),
                     "change": round(rs - es, 4), "jobs": demand.get(r["value"], 0)})  # fmt: skip
    seen = {r["id"] for r in rows}
    for s, n in demand.items():
        if s not in seen:  # asked for, and no CV has it
            rows.append({"id": s, "label": (tax.skills.get(s) or {}).get(lang) or s,
                         "recent_share": 0.0, "earlier_share": 0.0, "change": 0.0, "jobs": n})  # fmt: skip
    emerging = sorted(
        [r for r in rows if r["change"] > 0 and r["recent_share"] >= 0.02],
        key=lambda r: -r["change"],
    )[:limit]
    demanded = sorted(
        [r for r in rows if r["jobs"]], key=lambda r: (-r["jobs"], -r["recent_share"])
    )
    radar_ids = list(dict.fromkeys([r["id"] for r in demanded[:6]] + [r["id"] for r in emerging]))[
        :10
    ]
    by_id = {r["id"]: r for r in rows}
    return {
        "days": days,
        "recent": recent_n,
        "earlier": earlier_n,
        "radar": [by_id[i] for i in radar_ids],
        "emerging": emerging,
        "unmet_demand": [r for r in demanded if r["recent_share"] < 0.02][:limit],
    }
