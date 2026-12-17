"""Gold match relevance for the five sample jobs, computed from the synthetic ground truth
(what the generator put in each CV), not from the classifier the matcher uses.

Graded relevance:
  3  same role now, meets every must-have, and at least 70% of the weighted criteria
  2  held the role (now or before) and meets every must-have
  1  meets every must-have but comes from a related occupation (same ISCO sub-major group),
     or holds the role but misses one must-have
  0  otherwise
"""

from __future__ import annotations

import math

from talentlens_engine.jobs.profile import JobProfile
from talentlens_engine.search.query import Filters
from talentlens_engine.taxonomy import Taxonomy, load_taxonomy

from .search_corpus import Truth


def truth_meets(f: Filters, t: Truth, tax: Taxonomy) -> bool:
    if f.roles and not set(f.roles) & set(t.roles):
        return False
    skills = set(t.skills)
    if f.skills_all and not set(f.skills_all) <= skills:
        return False
    if f.skills_any and not set(f.skills_any) & skills:
        return False
    if f.min_years is not None and t.years < f.min_years:
        return False
    if f.max_years is not None and t.years > f.max_years:
        return False
    if f.countries:
        codes: set[str] = set()
        for c in f.countries:
            codes |= set(tax.region_countries(c)) if c in tax.regions else {c}
        where = {t.current_country} if f.country_scope == "current" else set(t.countries)
        if not codes & where:
            return False
    for lg in f.languages:
        if t.languages.get(lg.code, -1) < lg.min_level:
            return False
    if f.education_min is not None and t.education < f.education_min:
        return False
    if f.employer_groups and not set(f.employer_groups) & set(t.employer_groups):
        return False
    return True


def relevance(job: JobProfile, t: Truth, tax: Taxonomy | None = None) -> int:
    tax = tax or load_taxonomy()
    musts = [c for c in job.must_haves() if c.check is not None]
    missed = sum(not truth_meets(c.check, t, tax) for c in musts)
    met_weight = sum(
        c.weight for c in job.criteria if c.check is not None and truth_meets(c.check, t, tax)
    )
    checked = sum(c.weight for c in job.criteria if c.check is not None) or 1
    current = bool(t.roles) and t.roles[0] in job.roles
    held = bool(set(t.roles) & set(job.roles))
    subs = {tax.role_isco(r)[:2] for r in job.roles}
    related = any(tax.role_isco(r)[:2] in subs for r in t.roles if r in tax.roles)
    if current and missed == 0 and met_weight / checked >= 0.7:
        return 3
    if held and missed == 0:
        return 2
    if (related and missed == 0) or (held and missed == 1):
        return 1
    return 0


def ndcg_at(ranked: list[int], ideal: list[int], k: int = 10) -> float:
    def dcg(rels: list[int]) -> float:
        return sum((2**r - 1) / math.log2(i + 2) for i, r in enumerate(rels[:k]))

    best = dcg(sorted(ideal, reverse=True))
    return dcg(ranked) / best if best else 0.0
