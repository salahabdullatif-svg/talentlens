"""Deterministic classification of a stored profile: occupation (ISCO-08 unit group),
seniority, industries, countries of experience, languages, mapped skills, education level.

Pure code over the validated profile, so it works in Local-only mode, costs nothing and
gives the same answer every time. Protected attributes are not part of the profile and
are never read here.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import date

from pydantic import BaseModel

from ..extraction.schema import CandidateProfile
from . import Taxonomy, load_taxonomy

CEFR_RANK = {"A1": 1, "A2": 2, "B1": 3, "B2": 4, "C1": 5, "C2": 6, "native": 7}
EDUCATION_RANK = {
    "unknown": 0,
    "other": 0,
    "secondary": 1,
    "vocational": 2,
    "short_cycle": 3,
    "bachelor": 4,
    "master": 5,
    "doctorate": 6,
}
SENIORITY_LABELS = [
    "intern",
    "junior",
    "professional",
    "senior",
    "manager",
    "director",
    "executive",
]


class Classification(BaseModel):
    isco: str | None  # 4-digit unit group
    isco_title: str | None  # the title it was recognised from
    role: str | None  # main role id (roles.json), None when only the ISCO unit is known
    roles: list[str]  # every recognised role across the history, most recent first
    seniority: int  # 0 intern … 6 executive
    industries: list[str]
    employer_groups: list[str]  # e.g. "big_four"
    current_country: str | None
    countries: list[str]  # every country of experience, plus the current one
    months_by_country: dict[str, int]
    languages: dict[str, int]  # ISO code -> CEFR rank (0 = listed without level)
    skills: dict[str, int | None]  # skill id -> last year used (None: not dated)
    unmapped_skills: list[str]
    education: int  # highest level, EDUCATION_RANK
    employers: list[str]
    experience_months: int
    latest_activity_year: int | None


def _country(tax: Taxonomy, *texts: str | None) -> str | None:
    for t in texts:
        if t and (code := tax.country_index.exact(t)):
            return code
    for t in texts:
        if t and (hits := tax.country_index.find(t)):
            return hits[0].target
    return None


def _ordered_roles(profile: CandidateProfile) -> list:
    """Most recent first: current roles, then by end, then by start."""

    def key(e):
        return (1 if e.is_current else 0, e.end_ym or e.start_ym or "", e.start_ym or "")

    return sorted(profile.experiences, key=key, reverse=True)


def classify(profile: CandidateProfile, tax: Taxonomy | None = None) -> Classification:
    tax = tax or load_taxonomy()
    roles = _ordered_roles(profile)

    # Occupation: aliases found in role titles, weighted by recency, duration and how
    # specific the matched phrase is. The headline counts like the latest role.
    scores: dict[str, float] = defaultdict(float)
    source: dict[str, str] = {}
    titled = [(r.title, r.duration_months or 12) for r in roles]
    if profile.headline:
        titled.insert(0, (profile.headline, titled[0][1] if titled else 12))
    roles_seen: list[str] = []
    for rank, (title, months) in enumerate(titled):
        hits = tax.occupation_index.find(title, free_text=False)
        if not hits:
            continue
        best = max(hits, key=lambda h: h.end - h.start)
        weight = max(6, min(months, 120)) * (0.85**rank) * (1 + 0.25 * (best.end - best.start))
        scores[best.target] += weight
        source.setdefault(best.target, title)
        if not best.target.startswith("isco:") and best.target not in roles_seen:
            roles_seen.append(best.target)
    main = max(scores, key=lambda c: scores[c]) if scores else None
    isco = tax.role_isco(main) if main else None

    # Seniority: the latest role's title level, nudged by experience length when the
    # title carries no qualifier (heuristic, shown with its source in the UI).
    exp_months = profile.derived.total_experience_months
    level = roles[0].seniority if roles and roles[0].seniority is not None else 2
    if level == 2:
        if exp_months >= 96:
            level = 3
        elif 0 < exp_months < 24:
            level = 1
    if not roles:
        level = 0 if exp_months == 0 else level

    industries: list[str] = []
    groups: list[str] = []
    employers: list[str] = []
    months_by_country: dict[str, int] = defaultdict(int)
    for r in roles:
        for text in (r.industry, r.employer):
            for h in tax.industry_index.find(text or "", free_text=False):
                if h.target not in industries:
                    industries.append(h.target)
        if r.employer:
            employers.append(r.employer)
            for h in tax.employer_index.find(r.employer, free_text=False):
                if h.target not in groups:
                    groups.append(h.target)
        if code := _country(tax, r.country, r.city):
            months_by_country[code] += r.duration_months or 0
    current = _country(tax, profile.country, profile.city)
    countries = list(months_by_country)
    if current and current not in countries:
        countries.insert(0, current)

    languages: dict[str, int] = {}
    for lg in profile.languages:
        code = tax.language_index.exact(lg.language) or next(
            (h.target for h in tax.language_index.find(lg.language, free_text=False)), None
        )
        if code:
            rank = CEFR_RANK.get(lg.cefr or "", 0)
            languages[code] = max(languages.get(code, 0), rank)

    skills: dict[str, int | None] = {}
    unmapped: list[str] = []
    for s in profile.skills:
        ids = [x] if (x := tax.skill_index.exact(s.name)) else []
        if not ids:
            ids = list(dict.fromkeys(h.target for h in tax.skill_index.find(s.name)))
        if not ids:
            unmapped.append(s.name)
        for sid in ids:
            prev = skills.get(sid)
            skills[sid] = max(filter(None, [prev, s.last_used_year]), default=None)
    for c in profile.certifications:  # "AWS Certified …", "CISSP", "PMP" imply the skill
        for h in tax.skill_index.find(c.name):
            skills.setdefault(h.target, None)

    education = max((EDUCATION_RANK.get(e.level, 0) for e in profile.education), default=0)

    return Classification(
        isco=isco,
        isco_title=source.get(main) if main else None,
        role=main if main and not main.startswith("isco:") else None,
        roles=roles_seen,
        seniority=level,
        industries=industries,
        employer_groups=groups,
        current_country=current,
        countries=countries,
        months_by_country=dict(months_by_country),
        languages=languages,
        skills=skills,
        unmapped_skills=unmapped,
        education=education,
        employers=employers,
        experience_months=exp_months,
        latest_activity_year=profile.derived.latest_activity_year,
    )


def years_since(year: int | None, today: date | None = None) -> int | None:
    if year is None:
        return None
    return (today or date.today()).year - year
