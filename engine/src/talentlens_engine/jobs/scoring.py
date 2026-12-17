"""Scores computed in code (Section 3.6).

- `check_score`: how far a candidate's structured classification meets one criterion's
  check (0..1). Used for the stage-2 pre-score and the market-reality check.
- `final_score`: the Match Score 0–100, the weighted sum of the AI's per-criterion BARS
  scores (0–4). A criterion with insufficient evidence counts as 0 and is listed so the
  recruiter verifies it.
- `tier` and `hidden_gem`: fixed rules over those numbers, never a model's opinion.
"""

from __future__ import annotations

from typing import Any

from ..search.query import Filters
from ..taxonomy import Taxonomy
from .profile import JobProfile

ROLE_FIT_WEIGHT = 20  # implicit "is this the same occupation" weight in the pre-score

TIER_ORDER = {"strong": 0, "potential": 1, "stretch": 2, "not_a_match": 3}


def _isco_of(tax: Taxonomy, role: str | None) -> str | None:
    if not role:
        return None
    try:
        return tax.role_isco(role)
    except KeyError:
        return None


def role_fit(job_roles: list[str], cls: dict[str, Any], tax: Taxonomy) -> float:
    """1 for the same role, 0.75 for a role held earlier, 0.5 for the same ISCO
    sub-major group (e.g. 24xx business professionals), else 0."""
    if not job_roles:
        return 1.0
    if cls.get("role") in job_roles:
        return 1.0
    if set(cls.get("roles") or []) & set(job_roles):
        return 0.75
    isco = cls.get("isco") or _isco_of(tax, cls.get("role"))
    subs = {(_isco_of(tax, r) or "")[:2] for r in job_roles}
    if isco and isco[:2] in subs:
        return 0.5
    return 0.0


def check_score(f: Filters, cls: dict[str, Any], tax: Taxonomy, year: int) -> float:
    """Average of the parts of a structured check the candidate meets (partial credit for
    years, languages and education that fall a little short)."""
    parts: list[float] = []
    if f.roles:
        parts.append(role_fit(f.roles, cls, tax))
    if f.isco:
        isco = cls.get("isco") or ""
        parts.append(1.0 if any(isco.startswith(c) for c in f.isco) else 0.0)
    skills = cls.get("skills") or {}
    if f.skills_all:
        parts.append(sum(s in skills for s in f.skills_all) / len(f.skills_all))
    if f.skills_any:
        parts.append(1.0 if any(s in skills for s in f.skills_any) else 0.0)
    months = cls.get("experience_months") or 0
    if f.min_years:
        parts.append(min(1.0, months / (f.min_years * 12)))
    if f.max_years is not None:
        parts.append(1.0 if months <= f.max_years * 12 else 0.0)
    sen = cls.get("seniority") or 0
    if f.seniority_min is not None:
        parts.append(
            1.0 if sen >= f.seniority_min else max(0.0, 1 - 0.34 * (f.seniority_min - sen))
        )
    if f.seniority_max is not None:
        parts.append(1.0 if sen <= f.seniority_max else 0.0)
    if f.countries:
        codes: set[str] = set()
        for c in f.countries:
            codes |= set(tax.region_countries(c)) if c in tax.regions else {c}
        if f.country_scope == "current":
            ok = cls.get("current_country") in codes
        elif f.country_scope == "experience":
            ok = any((cls.get("months_by_country") or {}).get(c, 0) > 0 for c in codes)
        else:
            ok = bool(codes & set(cls.get("countries") or []))
        parts.append(1.0 if ok else 0.0)
    langs = cls.get("languages") or {}
    for lg in f.languages:
        have = langs.get(lg.code)
        if have is None:
            parts.append(0.0)
        elif lg.min_level <= 0 or have >= lg.min_level:
            parts.append(1.0)
        else:
            # Listed without a level (0) still counts for something.
            parts.append(0.5 if have == 0 else have / lg.min_level)
    if f.education_min is not None:
        edu = cls.get("education") or 0
        parts.append(1.0 if edu >= f.education_min else 0.5 if edu == f.education_min - 1 else 0.0)
    if f.industries:
        parts.append(1.0 if set(f.industries) & set(cls.get("industries") or []) else 0.0)
    if f.employer_groups:
        groups = set(cls.get("employer_groups") or [])
        parts.append(1.0 if set(f.employer_groups) & groups else 0.0)
    if f.active_within_years is not None:
        last = cls.get("latest_activity_year") or 0
        parts.append(1.0 if last >= year - f.active_within_years else 0.0)
    return sum(parts) / len(parts) if parts else 0.0


def prescore(
    profile: JobProfile, cls: dict[str, Any], tax: Taxonomy, year: int
) -> tuple[float, dict[str, float]]:
    """Stage-2 code score 0–100 from structured data only: the weighted share of the
    checkable criteria met, plus an implicit occupation fit. Criteria with no structured
    check (competencies…) are left to the AI and do not count here."""
    per: dict[str, float] = {}
    num = den = 0.0
    for c in profile.criteria:
        if c.check is None:
            continue
        s = check_score(c.check, cls, tax, year)
        per[c.id] = round(s, 3)
        num += c.weight * s
        den += c.weight
    has_role_criterion = any(c.check is not None and c.check.roles for c in profile.criteria)
    if profile.roles and not has_role_criterion:
        s = role_fit(profile.roles, cls, tax)
        per["_role"] = s
        num += ROLE_FIT_WEIGHT * s
        den += ROLE_FIT_WEIGHT
    return (round(num / den * 100, 1) if den else 0.0), per


def final_score(profile: JobProfile, scores: dict[str, dict[str, Any]]) -> float:
    """Σ weight × score/4 over all criteria; insufficient evidence counts as 0."""
    total = 0.0
    for c in profile.criteria:
        s = scores.get(c.id)
        if s and not s["insufficient_evidence"]:
            total += c.weight * s["score"] / 4
    return round(total, 1)


def tier(
    profile: JobProfile, scores: dict[str, dict[str, Any]], final: float
) -> tuple[str, list[str]]:
    """(tier, gaps). Gaps are the criteria that keep the candidate below "potential".

    - strong: every must-have scored 3+ and Match Score ≥ 75
    - potential: no must-have below 2 (unverified ones allowed) and Match Score ≥ 55
    - stretch: high potential, missing 1–2 criteria that can be trained (no non-trainable
      must-have missing) and Match Score ≥ 45
    - not_a_match: everything else. A suggestion only: nobody is rejected automatically.
    """

    def val(cid: str) -> int | None:
        s = scores.get(cid)
        if not s or s["insufficient_evidence"]:
            return None
        return int(s["score"])

    musts = profile.must_haves()
    must_vals = [val(c.id) for c in musts]
    if final >= 75 and all(v is not None and v >= 3 for v in must_vals):
        return "strong", []
    if final >= 55 and all(v is None or v >= 2 for v in must_vals):
        return "potential", []
    missing = [c for c in profile.criteria if (v := val(c.id)) is not None and v <= 1]
    hard = [c for c in missing if c.must_have and not c.trainable]
    gaps = [c for c in missing if c.trainable and (c.must_have or c.weight >= 10)]
    if not hard and 1 <= len(gaps) <= 2 and final >= 45:
        return "stretch", [c.id for c in gaps]
    return "not_a_match", [c.id for c in missing if c.must_have or c.weight >= 10]


def hidden_gem(
    profile: JobProfile, cls: dict[str, Any], tax: Taxonomy, final: float, tier_: str,
    transferable: list[Any],
) -> bool:  # fmt: skip
    """A good score from a different occupation, explained by transferable skills."""
    if tier_ == "not_a_match" or final < 60 or not transferable or not profile.roles:
        return False
    return role_fit(profile.roles, cls, tax) <= 0.5
