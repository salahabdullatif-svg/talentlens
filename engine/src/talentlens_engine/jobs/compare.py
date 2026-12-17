"""Comparison and decision room (Section 3.7).

- `comparison`: 2–5 candidates side by side for one job version: per-criterion scores with
  evidence (from the latest AI evaluation of that version), knock-outs missed, strengths
  and risks picked by code, stated availability and salary next to the job's budget.
- `pairwise`: the tie-breaker for two candidates within 5 points. The model compares both
  de-identified CVs criterion by criterion, twice, with the order swapped; a winner and the
  separating criterion are reported only where both orders agree (position-bias check).
"""

from __future__ import annotations

import json
from datetime import date
from typing import Any, Literal

from pydantic import BaseModel

from ..cards.card import _NAME_TOKEN, facts_block, load_source
from ..cards.consistency import consistency_flags
from ..db.database import Database
from ..errors import EngineError
from ..extraction.identity import deidentify
from ..extraction.schema import CandidateProfile
from ..extraction.spans import SpanLocator
from ..library.store import new_id
from ..llm.provider import ModelTier
from ..privacy.redact import SanitizedText
from ..search.engine import filter_sql
from ..taxonomy import load_taxonomy
from . import store
from .match import criteria_block
from .profile import JobProfile, knockout_filters

PROMPT_NAME = "pairwise_comparison"
PROMPT_VERSION = 1
MIN_COMPARE, MAX_COMPARE = 2, 5
TIE_MARGIN = 5.0  # points: below this, the tie-breaker is offered

_WORD = {"ar": ("المرشح أ", "المرشح ب"), "en": ("Candidate A", "Candidate B")}
_LANGUAGE_NAME = {"ar": "Arabic (Modern Standard)", "en": "English", "fr": "French"}


class CompareError(EngineError):
    status_code = 422
    code = "invalid_comparison"


# --- side by side ------------------------------------------------------------------------------


def _knockouts_failed(db: Database, profile: JobProfile, candidate_id: str) -> list[dict]:
    tax = load_taxonomy()
    out = []
    for c, f in knockout_filters(profile):
        w, p = filter_sql(f, tax)
        if not db.query_one(
            f"SELECT 1 AS ok FROM candidate_facets f WHERE f.candidate_id = ? AND {w}",
            (candidate_id, *p),
        ):
            out.append({"criterion_id": c.id, "label": c.label})
    return out


def _latest_result(db: Database, job_version_id: str, candidate_id: str) -> dict | None:
    """The newest evaluation of this candidate's current CV version for this job version."""
    return db.query_one(
        "SELECT r.run_id, r.status, r.score, r.tier, r.hidden_gem, r.confidence, r.result_json,"
        " r.prescore, r.error_code, r.version_id FROM match_results r"
        " JOIN match_runs m ON m.id = r.run_id"
        " JOIN candidates c ON c.id = r.candidate_id AND c.current_version_id = r.version_id"
        " WHERE m.job_version_id = ? AND r.candidate_id = ? AND r.status IN"
        " ('done', 'pending', 'running') ORDER BY (r.status = 'done') DESC, m.started_at DESC"
        " LIMIT 1",
        (job_version_id, candidate_id),
    )


def strengths_and_risks(
    profile: JobProfile, result: dict | None, knockouts: list[dict], flags: list[dict]
) -> tuple[list[dict], list[dict]]:
    """Chosen by fixed rules from the scores, never by the model."""
    strengths: list[dict] = []
    risks: list[dict] = [
        {"code": "knockout", "criterion_id": k["criterion_id"], "label": k["label"]}
        for k in knockouts
    ]
    if result:
        crit = result["criteria"]
        for c in sorted(profile.criteria, key=lambda c: -c.weight):
            s = crit.get(c.id)
            if not s:
                continue
            if (
                not s["insufficient_evidence"]
                and not s.get("unsupported")
                and s["score"] >= 3
                and c.weight >= 10
            ):
                strengths.append({"code": "strong_criterion", "criterion_id": c.id,
                                  "label": c.label, "score": s["score"]})  # fmt: skip
            if c.must_have and not s["insufficient_evidence"] and s["score"] <= 1:
                risks.append({"code": "weak_must_have", "criterion_id": c.id, "label": c.label})
            elif c.must_have and s["insufficient_evidence"]:
                risks.append({"code": "unverified_must_have", "criterion_id": c.id,
                              "label": c.label})  # fmt: skip
            if s.get("unsupported"):
                risks.append({"code": "unsupported_score", "criterion_id": c.id, "label": c.label})
    for f in flags:
        label = ", ".join(f.get("items") or [])
        risks.append({"code": f"flag_{f['kind']}", "criterion_id": None, "label": label})
    return strengths[:5], risks


def comparison(
    db: Database, job_id: str, candidate_ids: list[str], *, blind: bool, today: date | None = None
) -> dict[str, Any]:
    ids = list(dict.fromkeys(candidate_ids))
    if not MIN_COMPARE <= len(ids) <= MAX_COMPARE:
        raise CompareError(f"Compare {MIN_COMPARE} to {MAX_COMPARE} candidates.")
    job = store.get_job(db, job_id)
    profile = JobProfile.model_validate(job["profile"])
    today = today or date.today()
    people = []
    for cid in ids:
        row = db.query_one(
            "SELECT c.id, c.headline, c.current_version_id, v.profile_json, i.name, f.role,"
            " f.experience_months FROM candidates c"
            " JOIN candidate_versions v ON v.id = c.current_version_id"
            " LEFT JOIN candidate_identity i ON i.candidate_id = c.id"
            " LEFT JOIN candidate_facets f ON f.candidate_id = c.id"
            " WHERE c.id = ? AND c.deleted_at IS NULL",
            (cid,),
        )
        if not row:
            raise store.JobNotFound("Candidate not found.")
        cand = CandidateProfile.model_validate_json(row["profile_json"])
        res = _latest_result(db, job["current_version_id"], cid)
        result = json.loads(res["result_json"]) if res and res["result_json"] else None
        knock = _knockouts_failed(db, profile, cid)
        flags = [f.model_dump() for f in consistency_flags(cand, today)]
        strengths, risks = strengths_and_risks(profile, result, knock, flags)
        people.append(
            {
                "candidate_id": cid,
                "name": None if blind else row["name"],
                "headline": row["headline"],
                "role": row["role"],
                "experience_months": row["experience_months"],
                "availability": cand.availability,
                "expected_salary": cand.expected_salary,
                "status": res["status"] if res else "not_evaluated",
                "score": res["score"] if res else None,
                "tier": res["tier"] if res else None,
                "hidden_gem": bool(res["hidden_gem"]) if res else False,
                "confidence": res["confidence"] if res else None,
                "result": result,
                "knockouts_failed": knock,
                "strengths": strengths,
                "risks": risks,
            }
        )
    scored = sorted([p for p in people if p["score"] is not None], key=lambda p: -p["score"])
    close = [
        {"a": x["candidate_id"], "b": y["candidate_id"], "gap": round(x["score"] - y["score"], 1)}
        for x, y in zip(scored, scored[1:], strict=False)
        if x["score"] - y["score"] <= TIE_MARGIN
    ]
    pairs = [
        _pair_view(r)
        for r in db.query(
            "SELECT * FROM pairwise_results WHERE job_version_id = ?"
            " AND a_id IN (SELECT value FROM json_each(?)) AND b_id IN (SELECT value FROM json_each(?))"
            " ORDER BY created_at DESC",
            (job["current_version_id"], json.dumps(ids), json.dumps(ids)),
        )
    ]
    return {
        "job": {
            "id": job_id,
            "title": profile.title,
            "version": job["version"],
            "version_id": job["current_version_id"],
            "budget": profile.budget,
            "criteria": [c.model_dump(exclude={"check"}) for c in profile.criteria],
        },  # fmt: skip
        "candidates": people,
        "close_pairs": close,
        "pairwise": pairs,
        "tie_margin": TIE_MARGIN,
    }


# --- pairwise tie-breaker ------------------------------------------------------------------------


class PairCriterion(BaseModel):
    criterion_id: str
    better: Literal["A", "B", "equal"]
    rationale: str
    evidence_a: list[str]
    evidence_b: list[str]


class PairOutput(BaseModel):
    criteria: list[PairCriterion]
    overall: Literal["A", "B", "tie"]
    summary: str
    confidence: float


def _pair_view(r: dict) -> dict[str, Any]:
    out = {
        k: r[k] for k in ("id", "a_id", "b_id", "status", "cost_usd", "error_code", "created_at")
    }
    out["result"] = json.loads(r["result_json"]) if r["result_json"] else None
    return out


def _source(db: Database, candidate_id: str) -> tuple[str, CandidateProfile, Any]:
    row = db.query_one(
        "SELECT c.current_version_id, v.profile_json FROM candidates c"
        " JOIN candidate_versions v ON v.id = c.current_version_id WHERE c.id = ?",
        (candidate_id,),
    )
    if not row:
        raise store.JobNotFound("Candidate not found.")
    cand = CandidateProfile.model_validate_json(row["profile_json"])
    return row["current_version_id"], cand, load_source(db, row["current_version_id"], cand)


def _ask(llm, prompt, profile: JobProfile, first, second, language: str, today: date, use_cache):
    """One ordered comparison: `first` is shown as A."""
    (cand1, deid1), (cand2, deid2) = first, second
    text = (
        "=== CANDIDATE A ===\n" + deid1.sanitized.text + "\n\n=== CANDIDATE B ===\n"
        + deid2.sanitized.text
    )  # fmt: skip
    suffix = "\n\n".join(
        [
            criteria_block(profile),
            "Candidate A — " + facts_block(cand1, today),
            "Candidate B — " + facts_block(cand2, today),
            f"Output language: {_LANGUAGE_NAME.get(language, 'English')}.",
        ]
    )
    # Both texts were de-identified separately; the combined text carries no mapping and
    # quotes are restored per side below.
    return llm.run(
        operation=PROMPT_NAME,
        prompt=prompt,
        data=SanitizedText(text, {}),
        output_model=PairOutput,
        tier=ModelTier.DEEP,
        max_tokens=6000,
        system_suffix=suffix,
        use_cache=use_cache,
    )


def combine(
    profile: JobProfile, ab: PairOutput, ba: PairOutput, quote_a, quote_b, text_a, text_b
) -> dict[str, Any]:
    """Merge the two orders. `ba` was asked with B shown first, so its A/B are swapped."""
    swap = {"A": "B", "B": "A", "equal": "equal", "tie": "tie"}
    first = {c.criterion_id: c for c in ab.criteria}
    second = {c.criterion_id: c for c in ba.criteria}
    rows = []
    for crit in profile.criteria:
        x, y = first.get(crit.id), second.get(crit.id)
        if not x or not y:
            continue
        v1, v2 = x.better, swap[y.better]
        rows.append(
            {
                "criterion_id": crit.id,
                "label": crit.label,
                "weight": crit.weight,
                "better": v1 if v1 == v2 else "unclear",
                "consistent": v1 == v2,
                "rationale": text_a(x.rationale),
                "evidence_a": [quote_a(q) for q in x.evidence_a[:2]],
                "evidence_b": [quote_b(q) for q in x.evidence_b[:2]],
            }
        )
    w1, w2 = ab.overall, swap[ba.overall]
    winner = w1 if w1 == w2 else "unclear"
    deciding = [r for r in rows if r["consistent"] and r["better"] in ("A", "B")]
    if winner in ("A", "B"):
        deciding = [r for r in deciding if r["better"] == winner] or deciding
    separator = max(deciding, key=lambda r: r["weight"], default=None)
    return {
        "winner": winner,  # "A" | "B" | "tie" | "unclear" (the two orders disagree)
        "separator": separator["criterion_id"] if separator else None,
        "criteria": rows,
        "summary": text_a(ab.summary),
        "confidence": round(min(ab.confidence, ba.confidence), 2),
        "position_consistent": w1 == w2,
    }


def start_pairwise(db: Database, job_id: str, a_id: str, b_id: str) -> str:
    if a_id == b_id:
        raise CompareError("Choose two different candidates.")
    job = store.get_job(db, job_id)
    av, _, _ = _source(db, a_id)
    bv, _, _ = _source(db, b_id)
    pid = new_id()
    db.execute(
        "INSERT INTO pairwise_results (id, job_id, job_version_id, a_id, b_id, a_version_id,"
        " b_version_id, status) VALUES (?,?,?,?,?,?,?,'running')",
        (pid, job_id, job["current_version_id"], a_id, b_id, av, bv),
    )
    return pid


def run_pairwise(
    db: Database, llm, prompt, pair_id: str, *, language: str = "ar", use_cache: bool = True,
    today: date | None = None,
) -> None:  # fmt: skip
    """Fill a 'running' pairwise row. Errors are stored, never raised to a thread."""
    today = today or date.today()
    try:
        row = db.query_one("SELECT * FROM pairwise_results WHERE id = ?", (pair_id,))
        if not row:
            return
        version = db.query_one(
            "SELECT profile_json FROM job_versions WHERE id = ?", (row["job_version_id"],)
        )
        profile = JobProfile.model_validate_json(version["profile_json"])
        sides = []
        for cid in (row["a_id"], row["b_id"]):
            _, cand, source = _source(db, cid)
            sides.append((cand, deidentify(source.text), SpanLocator(source)))
        (ca, da, la), (cb, dbb, lb) = sides
        ab = _ask(llm, prompt, profile, (ca, da), (cb, dbb), language, today, use_cache)
        ba = _ask(llm, prompt, profile, (cb, dbb), (ca, da), language, today, use_cache)
        word_a, word_b = _WORD.get(language, _WORD["en"])

        def quoter(deid, locator):
            def q(text: str) -> dict:
                original = deid.sanitized.restore(text)
                span = locator.locate(original)
                return {"quote": original if span else _NAME_TOKEN.sub("…", original),
                        "span": span.model_dump() if span else None, "verified": span is not None}  # fmt: skip

            return q

        def text_a(v: str) -> str:
            return (
                _NAME_TOKEN.sub("", v).replace("Candidate A", word_a).replace("Candidate B", word_b)
            )

        res = combine(profile, ab.value, ba.value, quoter(da, la), quoter(dbb, lb), text_a, text_a)
        cost = sum(0.0 if r.cached else r.cost_usd for r in (ab, ba))
        db.execute(
            "UPDATE pairwise_results SET status = 'done', result_json = ?, ai_run_ids_json = ?,"
            " cost_usd = ? WHERE id = ?",
            (
                json.dumps(res, ensure_ascii=False),
                json.dumps([ab.run_id, ba.run_id]),
                cost,
                pair_id,
            ),
        )
    except Exception as e:
        code = e.code if isinstance(e, EngineError) else "pairwise_failed"
        try:
            db.execute(
                "UPDATE pairwise_results SET status = 'failed', error_code = ? WHERE id = ?",
                (code, pair_id),
            )
        except Exception:
            pass


def get_pairwise(db: Database, pair_id: str) -> dict[str, Any]:
    row = db.query_one("SELECT * FROM pairwise_results WHERE id = ?", (pair_id,))
    if not row:
        raise store.JobNotFound("Comparison not found.")
    return _pair_view(row)
