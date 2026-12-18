"""Three-stage matching (Section 3.6), the market-reality check and reverse matching.

Stage 1  hard filter in code: every must-have that has a structured check, as SQL over the
         facet tables. Nobody is rejected: candidates who fail a knock-out are simply not
         ranked for this job, and the market check says how many and why.
Stage 2  retrieval: the code pre-score (structured fit) fused by RRF with the hybrid search
         ranking of the job text (keywords + meaning). The top N go to stage 3.
Stage 3  deep evaluation: the AI scores the de-identified CV against every criterion on a
         0–4 scale with quotes; the Match Score, tier and hidden-gem flag are computed here.
"""

from __future__ import annotations

import json
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from typing import Any

from pydantic import BaseModel, Field

from ..cards.card import _NAME_TOKEN, facts_block, load_source
from ..db.database import Database
from ..errors import EngineError, LLMNotConfigured, LocalOnlyMode
from ..extraction.identity import deidentify
from ..extraction.schema import CandidateProfile
from ..extraction.spans import SpanLocator
from ..library.store import new_id, now
from ..llm.provider import ModelTier
from ..search.engine import RRF_K, SearchContext, filter_sql, search
from ..search.query import SearchQuery
from ..taxonomy import load_taxonomy
from . import store
from .profile import JobProfile, knockout_filters
from .scoring import TIER_ORDER, final_score, hidden_gem, prescore, tier

PROMPT_NAME = "criterion_scoring"
PROMPT_VERSION = 1
DEFAULT_TOP_N = 100
MAX_TOP_N = 300
WORKERS = 10  # stage-3 calls in flight; ~10 waves for 100 candidates (M7 perf, ADR-052)
MAX_TOKENS = 6000

_CANDIDATE_WORD = {"ar": "المرشح", "en": "the candidate", "fr": "le candidat"}
_LANGUAGE_NAME = {"ar": "Arabic (Modern Standard)", "en": "English", "fr": "French"}


class MatchInProgress(EngineError):
    status_code = 409
    code = "match_in_progress"


class RunNotFound(EngineError):
    status_code = 404
    code = "not_found"


# --- AI output ---------------------------------------------------------------------------


class CriterionScore(BaseModel):
    id: str
    score: int = Field(ge=0, le=4)
    insufficient_evidence: bool
    rationale: str
    evidence: list[str]


class Transferable(BaseModel):
    skill: str
    evidence: str


class ScoringOutput(BaseModel):
    criteria: list[CriterionScore]
    transferable_skills: list[Transferable]
    trainable_gaps: list[str]
    recommendation: str
    confidence: float
    notes: list[str]


# --- helpers -------------------------------------------------------------------------------


def _profile(job: dict[str, Any]) -> JobProfile:
    return JobProfile.model_validate(job["profile"])


def knockout_sql(profile: JobProfile, today: date | None = None) -> tuple[str, list[Any]]:
    tax = load_taxonomy()
    parts, params = ["1 = 1"], []
    for _c, f in knockout_filters(profile):
        w, p = filter_sql(f, tax, today)
        parts.append(f"({w})")
        params += p
    return " AND ".join(parts), params


def _pool_sql(pool_id: str | None) -> tuple[str, list[Any]]:
    if not pool_id:
        return "1 = 1", []
    return (
        "f.candidate_id IN (SELECT candidate_id FROM pool_members WHERE pool_id = ?)",
        [pool_id],
    )


def _count(db: Database, where: str, params: list[Any]) -> int:
    return db.query_one(
        f"SELECT count(*) AS n FROM candidate_facets f WHERE {where}", tuple(params)
    )["n"]


def job_text(profile: JobProfile) -> str:
    """What the job is about, for keyword and meaning retrieval."""
    tax = load_taxonomy()
    words = [profile.title]
    for r in profile.roles:
        if r in tax.roles:
            words.append(tax.roles[r]["en"])
    for c in profile.criteria:
        if c.kind in ("skill", "certification", "role", "experience"):
            words.append(c.label)
        if c.check:
            words += [tax.skills[s]["en"] for s in c.check.skills_all + c.check.skills_any
                      if s in tax.skills]  # fmt: skip
    return " ".join(dict.fromkeys(words))[:1000]


# --- market reality --------------------------------------------------------------------------


def market_check(db: Database, profile: JobProfile, pool_id: str | None = None) -> dict:
    """How many people in the archive meet each must-have, all of them, and what relaxing
    one would change ("Only 2 of 1,430 meet all must-haves; relaxing X expands to 37")."""
    tax = load_taxonomy()
    pw, pp = _pool_sql(pool_id)
    total = _count(db, pw, pp)
    ko = knockout_filters(profile)
    clauses = [filter_sql(f, tax) for _c, f in ko]

    def count_with(idx: list[int]) -> int:
        where, params = pw, list(pp)
        for i in idx:
            where += f" AND ({clauses[i][0]})"
            params += clauses[i][1]
        return _count(db, where, params)

    every = count_with(list(range(len(ko))))
    items = []
    for i, (c, _f) in enumerate(ko):
        alone = count_with([i])
        without = count_with([j for j in range(len(ko)) if j != i]) if len(ko) > 1 else total
        items.append(
            {
                "criterion_id": c.id,
                "label": c.label,
                "meet": alone,
                "relaxed_total": without,
                "gain": without - every,
            }
        )
    softer = []
    for i, (c, f) in enumerate(ko):
        if f.min_years and f.min_years >= 2:
            years = max(1, round(f.min_years * 0.7))
            soft = f.model_copy(update={"min_years": years})
            w, p = filter_sql(soft, tax)
            others = [j for j in range(len(ko)) if j != i]
            where, params = f"{pw} AND ({w})", [*pp, *p]
            for j in others:
                where += f" AND ({clauses[j][0]})"
                params += clauses[j][1]
            softer.append(
                {"criterion_id": c.id, "kind": "min_years", "from": f.min_years, "to": years,
                 "total": _count(db, where, params)}
            )  # fmt: skip
    best = max(items, key=lambda x: x["gain"], default=None)
    return {
        "pool": total,
        "meet_all": every,
        "must_haves": items,
        "softer": softer,
        "unchecked": [
            {"criterion_id": c.id, "label": c.label}
            for c in profile.must_haves()
            if c.check is None
        ],
        "suggestion": best if best and best["gain"] > 0 else None,
    }


# --- stages 1 and 2 ---------------------------------------------------------------------------


def retrieve(
    ctx: SearchContext,
    profile: JobProfile,
    top_n: int,
    pool_id: str | None = None,
    today: date | None = None,
) -> tuple[int, int, list[dict[str, Any]]]:
    """(pool size, passed knock-outs, ranked shortlist of top_n)."""
    db, tax = ctx.db, load_taxonomy()
    year = (today or date.today()).year
    pw, pp = _pool_sql(pool_id)
    pool_size = _count(db, pw, pp)
    kw, kp = knockout_sql(profile, today)
    rows = db.query(
        "SELECT f.rid, f.candidate_id, f.version_id, k.classification_json"
        " FROM candidate_facets f JOIN candidate_classification k ON k.rid = f.rid"
        f" WHERE {pw} AND {kw}",
        (*pp, *kp),
    )
    scored = []
    for r in rows:
        s, per = prescore(profile, json.loads(r["classification_json"]), tax, year)
        scored.append((r, s, per))
    scored.sort(key=lambda x: (-x[1], x[0]["rid"]))
    pre_rank = {x[0]["rid"]: i for i, x in enumerate(scored)}
    passed = {x[0]["rid"] for x in scored}
    # Hybrid retrieval of the job text; only its ranking of people who passed is used.
    sem_rank: dict[int, int] = {}
    try:
        res = search(
            SearchContext(db=db, blind=True, embedder=ctx.embedder, vectors=ctx.vectors),
            SearchQuery(semantic=job_text(profile), limit=200),
        )
        ids = [it["id"] for it in res["items"]]
        if ids:
            rid_of = {
                r["candidate_id"]: r["rid"]
                for r in db.query(
                    "SELECT rid, candidate_id FROM candidate_facets"
                    " WHERE candidate_id IN (SELECT value FROM json_each(?))",
                    (json.dumps(ids),),
                )
            }
            ranked = [rid_of[i] for i in ids if rid_of.get(i) in passed]
            sem_rank = {rid: i for i, rid in enumerate(ranked)}
    except Exception:  # retrieval must not fail the run; the pre-score alone still ranks
        sem_rank = {}

    def fused(x) -> float:
        rid = x[0]["rid"]
        v = 2.0 / (RRF_K + pre_rank[rid] + 1)  # structured fit counts double
        if rid in sem_rank:
            v += 1.0 / (RRF_K + sem_rank[rid] + 1)
        return v

    fused_order = sorted(scored, key=lambda x: (-fused(x), pre_rank[x[0]["rid"]]))
    shortlist = [
        {
            "candidate_id": r["candidate_id"],
            "version_id": r["version_id"],
            "retrieval_rank": i + 1,
            "prescore": s,
            "prescore_detail": per,
            "keyword_rank": sem_rank.get(r["rid"], -1) + 1 or None,
        }
        for i, (r, s, per) in enumerate(fused_order[:top_n])
    ]
    return pool_size, len(scored), shortlist


def start_run(
    ctx: SearchContext,
    job_id: str,
    *,
    deep: bool,
    top_n: int = DEFAULT_TOP_N,
    pool_id: str | None = None,
    today: date | None = None,
) -> dict[str, Any]:
    """Stages 1–2 (fast, synchronous) and the run record; stage 3 runs in `execute_run`.
    A running match for the same job is cancelled: the newest job version wins."""
    db = ctx.db
    job = store.get_job(db, job_id)
    profile = _profile(job)
    top_n = max(1, min(MAX_TOP_N, top_n))
    db.execute(
        "UPDATE match_runs SET status = 'cancelled', finished_at = ? WHERE job_id = ?"
        " AND status = 'running' AND kind = 'rank'",
        (now(), job_id),
    )
    pool_size, passed, shortlist = retrieve(ctx, profile, top_n, pool_id, today)
    run_id = new_id()
    status = "running" if deep and shortlist else "done"
    with db.transaction() as conn:
        conn.execute(
            "INSERT INTO match_runs (id, job_id, job_version_id, status, deep, top_n, pool_id,"
            " pool_size, passed_knockout, retrieved, finished_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (
                run_id, job_id, job["current_version_id"], status, int(deep), top_n, pool_id,
                pool_size, passed, len(shortlist), None if status == "running" else now(),
            ),
        )  # fmt: skip
        conn.executemany(
            "INSERT INTO match_results (run_id, candidate_id, version_id, retrieval_rank,"
            " prescore, prescore_json, status) VALUES (?,?,?,?,?,?,?)",
            [
                (
                    run_id,
                    s["candidate_id"],
                    s["version_id"],
                    s["retrieval_rank"],
                    s["prescore"],
                    json.dumps(s["prescore_detail"]),
                    "pending" if deep else "skipped",
                )  # fmt: skip
                for s in shortlist
            ],
        )
    return get_run(db, run_id)


def start_compare_run(
    ctx: SearchContext, job_id: str, candidate_ids: list[str], today: date | None = None
) -> dict[str, Any]:
    """AI evaluation of candidates the recruiter picked (comparison room). No knock-out
    filter: the comparison shows which must-haves each one misses instead."""
    db = ctx.db
    job = store.get_job(db, job_id)
    profile = _profile(job)
    tax = load_taxonomy()
    year = (today or date.today()).year
    rows = db.query(
        "SELECT f.candidate_id, f.version_id, k.classification_json FROM candidate_facets f"
        " JOIN candidate_classification k ON k.rid = f.rid"
        " WHERE f.candidate_id IN (SELECT value FROM json_each(?))",
        (json.dumps(candidate_ids),),
    )
    order = {cid: i for i, cid in enumerate(candidate_ids)}
    rows.sort(key=lambda r: order[r["candidate_id"]])
    run_id = new_id()
    with db.transaction() as conn:
        conn.execute(
            "INSERT INTO match_runs (id, job_id, job_version_id, status, deep, top_n, kind,"
            " pool_size, passed_knockout, retrieved) VALUES (?,?,?,'running',1,?,'compare',?,?,?)",
            (run_id, job_id, job["current_version_id"], len(rows), len(rows), len(rows), len(rows)),
        )
        for i, r in enumerate(rows):
            pre, per = prescore(profile, json.loads(r["classification_json"]), tax, year)
            conn.execute(
                "INSERT INTO match_results (run_id, candidate_id, version_id, retrieval_rank,"
                " prescore, prescore_json, status) VALUES (?,?,?,?,?,?,'pending')",
                (run_id, r["candidate_id"], r["version_id"], i + 1, pre, json.dumps(per)),
            )
    return get_run(db, run_id)


# --- stage 3 ---------------------------------------------------------------------------------


def criteria_block(profile: JobProfile) -> str:
    lines = [f"Job title: {profile.title}"]
    if profile.purpose:
        lines.append(f"Purpose: {profile.purpose}")
    if profile.min_years is not None:
        lines.append(f"Experience wanted: {profile.min_years:g}+ years")
    lines.append("Job criteria (score every id):")
    for c in profile.criteria:
        tag = "MUST-HAVE" if c.must_have else "nice-to-have"
        lines.append(f"- id: {c.id} | {tag} | {c.kind} | {c.label}")
        if c.description:
            lines.append(f"  what good looks like: {c.description}")
        for ind in c.indicators:
            lines.append(f"  indicator: {ind}")
    return "\n".join(lines)


def build_result(
    profile: JobProfile,
    out: ScoringOutput,
    restore,
    locator: SpanLocator,
    cls: dict[str, Any],
    language: str,
) -> dict[str, Any]:
    word = _CANDIDATE_WORD.get(language, "the candidate")
    stats = {"total": 0, "found": 0}

    def text(value: str) -> str:
        return restore(_NAME_TOKEN.sub(word, value))

    def quote(q: str) -> dict[str, Any]:
        original = restore(q)
        span = locator.locate(original)
        stats["total"] += 1
        stats["found"] += span is not None
        return {
            "quote": original if span else _NAME_TOKEN.sub("…", original),
            "span": span.model_dump() if span else None,
            "verified": span is not None,
        }

    by_id = {c.id: c for c in out.criteria}
    scores: dict[str, dict[str, Any]] = {}
    for c in profile.criteria:
        got = by_id.get(c.id)
        if got is None:
            scores[c.id] = {"score": 0, "insufficient_evidence": True, "rationale": "",
                            "evidence": [], "missing": True}  # fmt: skip
            continue
        ev = [quote(q) for q in got.evidence[:3]]
        insufficient = got.insufficient_evidence
        score = 0 if insufficient else got.score
        # A score of 2+ must rest on a quote that is really in the CV.
        unsupported = score >= 2 and not any(e["verified"] for e in ev)
        scores[c.id] = {
            "score": score,
            "insufficient_evidence": insufficient,
            "rationale": text(got.rationale),
            "evidence": ev,
            "unsupported": unsupported,
        }
    final = final_score(profile, scores)
    tier_, gaps = tier(profile, scores, final)
    transferable = [
        {"skill": text(t.skill), "evidence": quote(t.evidence)} for t in out.transferable_skills[:5]
    ]
    known = {c.id for c in profile.criteria}
    return {
        "criteria": scores,
        "score": final,
        "tier": tier_,
        "gaps": gaps,
        "trainable_gaps": [g for g in out.trainable_gaps if g in known],
        "transferable_skills": transferable,
        "hidden_gem": hidden_gem(profile, cls, load_taxonomy(), final, tier_, transferable),
        "recommendation": text(out.recommendation),
        "confidence": max(0.0, min(1.0, out.confidence)),
        "notes": [text(n) for n in out.notes[:5]],
        "evidence_total": stats["total"],
        "evidence_found": stats["found"],
        "verify": [c.id for c in profile.must_haves() if scores[c.id]["insufficient_evidence"]],
    }


_FATAL = (LocalOnlyMode, LLMNotConfigured)


def _is_fatal(e: Exception) -> bool:
    return isinstance(e, _FATAL) or getattr(e, "code", "") in ("spend_cap_exceeded",)


def evaluate_one(
    db: Database,
    llm,
    prompt,
    run_id: str,
    candidate_id: str,
    profile: JobProfile,
    *,
    language: str,
    use_cache: bool,
    today: date,
) -> float:
    """Score one shortlisted candidate. Returns the cost; raises only fatal errors."""
    row = db.query_one(
        "SELECT r.version_id, v.profile_json, k.classification_json FROM match_results r"
        " JOIN candidate_versions v ON v.id = r.version_id"
        " LEFT JOIN candidate_facets f ON f.candidate_id = r.candidate_id"
        " LEFT JOIN candidate_classification k ON k.rid = f.rid"
        " WHERE r.run_id = ? AND r.candidate_id = ?",
        (run_id, candidate_id),
    )
    if not row:
        return 0.0  # erased meanwhile
    db.execute(
        "UPDATE match_results SET status = 'running', updated_at = ? WHERE run_id = ?"
        " AND candidate_id = ?",
        (now(), run_id, candidate_id),
    )
    try:
        cand = CandidateProfile.model_validate_json(row["profile_json"])
        source = load_source(db, row["version_id"], cand)
        deid = deidentify(source.text)
        suffix = "\n\n".join(
            [
                criteria_block(profile),
                facts_block(cand, today),
                f"Output language: {_LANGUAGE_NAME.get(language, 'English')}.",
            ]
        )
        result = llm.run(
            operation=PROMPT_NAME,
            prompt=prompt,
            data=deid.sanitized,
            output_model=ScoringOutput,
            tier=ModelTier.DEEP,
            max_tokens=MAX_TOKENS,
            system_suffix=suffix,
            use_cache=use_cache,
        )
        cls = json.loads(row["classification_json"]) if row["classification_json"] else {}
        res = build_result(
            profile, result.value, deid.sanitized.restore, SpanLocator(source), cls, language
        )
        db.execute(
            "UPDATE match_results SET status = 'done', score = ?, tier = ?, hidden_gem = ?,"
            " confidence = ?, result_json = ?, ai_run_id = ?, cached = ?, updated_at = ?"
            " WHERE run_id = ? AND candidate_id = ?",
            (
                res["score"], res["tier"], int(res["hidden_gem"]), res["confidence"],
                json.dumps(res, ensure_ascii=False), result.run_id, int(result.cached), now(),
                run_id, candidate_id,
            ),
        )  # fmt: skip
        return 0.0 if result.cached else result.cost_usd
    except Exception as e:
        code = e.code if isinstance(e, EngineError) else "evaluation_failed"
        db.execute(
            "UPDATE match_results SET status = ?, error_code = ?, updated_at = ?"
            " WHERE run_id = ? AND candidate_id = ?",
            ("pending" if _is_fatal(e) else "failed", code, now(), run_id, candidate_id),
        )
        if _is_fatal(e):
            raise
        return 0.0


def _run_status(db: Database, run_id: str) -> str | None:
    row = db.query_one("SELECT status FROM match_runs WHERE id = ?", (run_id,))
    return row["status"] if row else None


def execute_run(
    db: Database,
    llm,
    prompt,
    run_id: str,
    *,
    language: str = "ar",
    use_cache: bool = True,
    workers: int = WORKERS,
    today: date | None = None,
) -> None:
    """Stage 3 over the shortlist, best-ranked first, in parallel. Progress is visible
    through match_results as each one finishes; cancelling stops new evaluations."""
    today = today or date.today()
    try:
        run = db.query_one("SELECT * FROM match_runs WHERE id = ?", (run_id,))
        if not run or run["status"] != "running":
            return
        version = db.query_one(
            "SELECT profile_json FROM job_versions WHERE id = ?", (run["job_version_id"],)
        )
        profile = JobProfile.model_validate_json(version["profile_json"])
        todo = [
            r["candidate_id"]
            for r in db.query(
                "SELECT candidate_id FROM match_results WHERE run_id = ? AND status = 'pending'"
                " ORDER BY retrieval_rank",
                (run_id,),
            )
        ]
        fatal: list[Exception] = []
        cost = [0.0]
        lock = threading.Lock()

        def one(cid: str) -> None:
            if fatal or _run_status(db, run_id) != "running":
                return
            try:
                c = evaluate_one(
                    db, llm, prompt, run_id, cid, profile,
                    language=language, use_cache=use_cache, today=today,
                )  # fmt: skip
                with lock:
                    cost[0] += c
            except Exception as e:  # fatal: stop the run
                with lock:
                    fatal.append(e)

        with ThreadPoolExecutor(max_workers=max(1, workers), thread_name_prefix="match") as pool:
            list(pool.map(one, todo))
        counts = _counts(db, run_id)
        if fatal:
            e = fatal[0]
            code = e.code if isinstance(e, EngineError) else "match_failed"
            msg = e.message if isinstance(e, EngineError) else "Matching stopped."
            db.execute(
                "UPDATE match_runs SET status = 'failed', error_code = ?, error_message = ?,"
                " evaluated = ?, failed = ?, cost_usd = cost_usd + ?, finished_at = ?"
                " WHERE id = ?",
                (code, msg, counts["done"], counts["failed"], cost[0], now(), run_id),
            )
            return
        db.execute(
            "UPDATE match_runs SET status = CASE WHEN status = 'running' THEN 'done'"
            " ELSE status END, evaluated = ?, failed = ?, cost_usd = cost_usd + ?,"
            " finished_at = COALESCE(finished_at, ?) WHERE id = ?",
            (counts["done"], counts["failed"], cost[0], now(), run_id),
        )
    except Exception:
        try:
            db.execute(
                "UPDATE match_runs SET status = 'failed', error_code = 'match_failed',"
                " finished_at = ? WHERE id = ? AND status = 'running'",
                (now(), run_id),
            )
        except Exception:
            pass  # the vault was locked meanwhile


def cancel_run(db: Database, run_id: str) -> dict[str, Any]:
    get_run(db, run_id)
    db.execute(
        "UPDATE match_runs SET status = 'cancelled', finished_at = ? WHERE id = ?"
        " AND status = 'running'",
        (now(), run_id),
    )
    return get_run(db, run_id)


# --- reading -------------------------------------------------------------------------------


def _counts(db: Database, run_id: str) -> dict[str, int]:
    out = {"pending": 0, "running": 0, "done": 0, "failed": 0, "skipped": 0}
    for r in db.query(
        "SELECT status, count(*) AS n FROM match_results WHERE run_id = ? GROUP BY status",
        (run_id,),
    ):
        out[r["status"]] = r["n"]
    return out


def get_run(db: Database, run_id: str) -> dict[str, Any]:
    run = db.query_one("SELECT * FROM match_runs WHERE id = ?", (run_id,))
    if not run:
        raise RunNotFound("Match run not found.")
    run["deep"] = bool(run["deep"])
    run["progress"] = _counts(db, run_id)
    run["tiers"] = {
        r["tier"]: r["n"]
        for r in db.query(
            "SELECT tier, count(*) AS n FROM match_results WHERE run_id = ? AND tier IS NOT NULL"
            " GROUP BY tier",
            (run_id,),
        )
    }
    run["hidden_gems"] = db.query_one(
        "SELECT count(*) AS n FROM match_results WHERE run_id = ? AND hidden_gem = 1", (run_id,)
    )["n"]
    v = db.query_one("SELECT version FROM job_versions WHERE id = ?", (run["job_version_id"],))
    run["job_version"] = v["version"] if v else None
    return run


def run_results(db: Database, run_id: str, blind: bool, language: str) -> list[dict[str, Any]]:
    """Evaluated candidates by tier then Match Score; the rest in retrieval order."""
    get_run(db, run_id)
    rows = db.query(
        "SELECT r.candidate_id, r.retrieval_rank, r.prescore, r.prescore_json, r.status, r.score,"
        " r.tier, r.hidden_gem, r.confidence, r.result_json, r.cached, r.error_code,"
        " c.headline, f.role, f.experience_months, f.current_country, i.name"
        " FROM match_results r JOIN candidates c ON c.id = r.candidate_id"
        " LEFT JOIN candidate_facets f ON f.candidate_id = r.candidate_id"
        " LEFT JOIN candidate_identity i ON i.candidate_id = r.candidate_id"
        " WHERE r.run_id = ?",
        (run_id,),
    )
    for r in rows:
        r["hidden_gem"] = bool(r["hidden_gem"])
        r["cached"] = bool(r["cached"])
        r["prescore_detail"] = json.loads(r.pop("prescore_json") or "{}")
        r["result"] = json.loads(r.pop("result_json")) if r["result_json"] else None
        if blind:
            r["name"] = None
    rows.sort(
        key=lambda r: (
            r["status"] != "done",
            TIER_ORDER.get(r["tier"] or "", 9),
            -(r["score"] or 0),
            r["retrieval_rank"],
        )
    )
    return rows


def list_runs(db: Database, job_id: str) -> list[dict[str, Any]]:
    return [
        get_run(db, r["id"])
        for r in db.query(
            "SELECT id FROM match_runs WHERE job_id = ? AND kind = 'rank'"
            " ORDER BY started_at DESC LIMIT 20",
            (job_id,),
        )
    ]


# --- reverse matching ---------------------------------------------------------------------


def jobs_for_candidate(db: Database, candidate_id: str, today: date | None = None) -> list[dict]:
    """Best jobs for one candidate: knock-outs checked in code, the pre-score, and the
    latest deep evaluation when one exists."""
    tax = load_taxonomy()
    year = (today or date.today()).year
    me = db.query_one(
        "SELECT f.rid, k.classification_json FROM candidate_facets f"
        " JOIN candidate_classification k ON k.rid = f.rid WHERE f.candidate_id = ?",
        (candidate_id,),
    )
    if not me:
        return []
    cls = json.loads(me["classification_json"])
    out = []
    for j in db.query(
        "SELECT j.id, j.title, j.status, v.profile_json, v.version FROM job_profiles j"
        " JOIN job_versions v ON v.id = j.current_version_id"
        " WHERE j.deleted_at IS NULL AND j.status != 'closed'"
    ):
        profile = JobProfile.model_validate_json(j["profile_json"])
        failed = []
        for c, f in knockout_filters(profile):
            w, p = filter_sql(f, tax, today)
            if not db.query_one(
                f"SELECT 1 AS ok FROM candidate_facets f WHERE f.rid = ? AND {w}", (me["rid"], *p)
            ):
                failed.append({"criterion_id": c.id, "label": c.label})
        pre, _ = prescore(profile, cls, tax, year)
        deep = db.query_one(
            "SELECT r.score, r.tier, r.hidden_gem, r.run_id, m.job_version_id FROM match_results r"
            " JOIN match_runs m ON m.id = r.run_id WHERE m.job_id = ? AND r.candidate_id = ?"
            " AND r.status = 'done' ORDER BY m.started_at DESC LIMIT 1",
            (j["id"], candidate_id),
        )
        out.append(
            {
                "job_id": j["id"],
                "title": j["title"],
                "status": j["status"],
                "version": j["version"],
                "knockouts_failed": failed,
                "prescore": pre,
                "score": deep["score"] if deep else None,
                "tier": deep["tier"] if deep else None,
                "hidden_gem": bool(deep["hidden_gem"]) if deep else False,
                "run_id": deep["run_id"] if deep else None,
            }
        )
    out.sort(
        key=lambda x: (bool(x["knockouts_failed"]), -(x["score"] if x["score"] is not None
                       else x["prescore"]))
    )  # fmt: skip
    return out
