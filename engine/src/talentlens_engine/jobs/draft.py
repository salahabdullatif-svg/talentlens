"""AI drafting of a job profile (prompt `job_profile`).

The model returns plain words ("IFRS", "the Gulf", "fluent Arabic"); this module maps them to
taxonomy ids locally, exactly as natural-language search does, computes the weights from the
model's 1–5 importance in code, and never lets a "native" language level through.
"""

from __future__ import annotations

import re
import unicodedata
from typing import Literal

from pydantic import BaseModel, Field

from ..privacy.redact import Sanitizer
from ..search.nl import AiFilters, AiLanguage, from_ai
from ..search.query import Filters
from ..taxonomy import load_taxonomy
from ..taxonomy.classify import CEFR_RANK
from .profile import Criterion, CriterionKind, JobProfile, rebalance

PROMPT_NAME = "job_profile"
PROMPT_VERSION = 1


class AiCriterion(BaseModel):
    label: str
    description: str
    kind: CriterionKind
    must_have: bool
    importance: int = Field(ge=1, le=5)
    trainable: bool
    indicators: list[str]
    skills: list[str]
    min_years: float | None
    occupations: list[str]
    languages: list[AiLanguage]
    education: Literal["none", "bachelor", "master", "doctorate"]
    places: list[str]
    place_scope: Literal["any", "current", "experience"]
    industries: list[str]
    employer_groups: list[Literal["big_four"]]


class AiJob(BaseModel):
    title: str
    purpose: str
    responsibilities: list[str]
    location: str
    employment_type: str
    min_years: float | None
    ideal_years: float | None
    occupations: list[str]
    criteria: list[AiCriterion]
    ignored_protected: list[str]


class Draft(BaseModel):
    profile: JobProfile
    ignored: list[str] = Field(default_factory=list)  # protected phrases dropped from the input
    unmapped: list[str] = Field(default_factory=list)  # words not found in the taxonomy
    model: str | None = None
    cached: bool = False
    run_id: str | None = None


def _slug(label: str, used: set[str], n: int) -> str:
    ascii_ = unicodedata.normalize("NFKD", label).encode("ascii", "ignore").decode()
    base = re.sub(r"[^a-z0-9]+", "_", ascii_.lower()).strip("_")[:32] or f"c{n}"
    cid, k = base, 2
    while cid in used:
        cid = f"{base}_{k}"
        k += 1
    used.add(cid)
    return cid


def _check(c: AiCriterion) -> tuple[Filters | None, list[str]]:
    langs = [
        # "native" is never a requirement: it stands in for origin. Fluent is the ceiling.
        AiLanguage(language=lg.language, level="fluent" if lg.level == "native" else lg.level)
        for lg in c.languages
    ]
    interp = from_ai(
        c.label,
        AiFilters(
            occupations=c.occupations,
            skills=c.skills,
            skills_mode="any",  # one criterion = one requirement; synonyms are alternatives
            min_years=c.min_years,
            max_years=None,
            seniority="none",
            places=c.places,
            place_scope=c.place_scope,
            languages=langs,
            education=c.education,
            industries=c.industries,
            employer_groups=list(c.employer_groups),
            keywords=[],
            ignored_protected=[],
        ),
    )
    f = interp.query.filters
    for lg in f.languages:
        lg.min_level = min(lg.min_level, CEFR_RANK["C1"])
    # Report what could not be checked in code: a list of alternatives is fine as long
    # as one of them is known; a place is reported on its own.
    kinds = {ch.kind for ch in interp.chips}
    sources = {ch.source for ch in interp.chips}
    unmapped: list[str] = []
    if c.skills and "skill" not in kinds:
        unmapped += c.skills
    if c.occupations and not kinds & {"role", "isco"}:
        unmapped += c.occupations
    unmapped += [p for p in c.places if p not in sources]
    return (None if f.is_empty() else f), unmapped


def to_profile(out: AiJob, language: str) -> Draft:
    tax = load_taxonomy()
    used: set[str] = set()
    crits: list[Criterion] = []
    unmapped: list[str] = []
    for i, c in enumerate(out.criteria[:30], start=1):
        check, miss = _check(c)
        unmapped.extend(miss)
        crits.append(
            Criterion(
                id=_slug(c.label, used, i), kind=c.kind, label=c.label[:200],
                description=c.description[:1000], indicators=c.indicators[:8],
                must_have=c.must_have, weight=0, trainable=c.trainable, check=check,
            )
        )  # fmt: skip
    if not crits:
        crits.append(Criterion(id="fit", kind="other", label=out.title or "Fit", weight=0))
    weights = rebalance([max(1, min(5, c.importance)) for c in out.criteria[:30]] or [1])
    for c, w in zip(crits, weights, strict=True):
        c.weight = w
    roles: list[str] = []
    for occ in out.occupations:
        target = tax.occupation_index.exact(occ) or next(
            (h.target for h in tax.occupation_index.find(occ, free_text=False)), None
        )
        if target and not target.startswith("isco:") and target not in roles:
            roles.append(target)
    profile = JobProfile(
        title=(out.title or "Untitled job")[:200],
        language=language if language in ("ar", "en", "fr") else "en",
        purpose=out.purpose[:2000],
        responsibilities=[r[:500] for r in out.responsibilities[:20]],
        location=out.location[:200],
        employment_type=out.employment_type[:100],
        min_years=out.min_years if out.min_years is None or 0 <= out.min_years <= 50 else None,
        ideal_years=out.ideal_years
        if out.ideal_years is None or 0 <= out.ideal_years <= 50
        else None,
        roles=roles,
        criteria=crits,
    )
    return Draft(
        profile=profile, ignored=list(out.ignored_protected), unmapped=sorted(set(unmapped))
    )


_LANG_NAME = {"ar": "Arabic", "en": "English", "fr": "French"}


def draft_profile(text: str, language: str, llm, prompt, *, use_cache: bool = True) -> Draft:
    """Send the job text (contact details tokenized, as untrusted data) to the deep model."""
    from ..llm.provider import ModelTier

    result = llm.run(
        operation=PROMPT_NAME,
        prompt=prompt,
        data=Sanitizer().sanitize(text[:60_000], {}),
        output_model=AiJob,
        tier=ModelTier.DEEP,
        max_tokens=6000,
        system_suffix=f"Output language: {_LANG_NAME.get(language, 'English')}.",
        use_cache=use_cache,
    )
    draft = to_profile(result.value, language)
    draft.model, draft.cached, draft.run_id = result.model, result.cached, result.run_id
    return draft
