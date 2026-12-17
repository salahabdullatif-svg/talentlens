"""Job profile (Section 3.5): what the role needs, as weighted criteria.

- Every criterion has a weight; the weights of a profile sum to exactly 100.
- A must-have criterion is a knock-out. When it can be expressed on structured data
  (`check`: roles, skills, years, languages, education, places …) the matcher applies it in
  code before any AI call (stage 1). A must-have without a `check` is judged by the AI in
  stage 3 and still knocks out a candidate who clearly lacks it.
- The proxy-bias guard (code, not AI) warns when a criterion is likely to stand in for a
  protected attribute: age (graduation years, maximum experience, "young"), gender,
  nationality, religion, marital status, "native speaker", photos, neighbourhoods.
"""

from __future__ import annotations

import re
from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator

from ..search.query import Filters
from ..text.arabic import normalize_arabic

CriterionKind = Literal[
    "role", "skill", "experience", "education", "language", "certification", "location",
    "competency", "other",
]  # fmt: skip


class Criterion(BaseModel):
    id: str = Field(pattern=r"^[a-z0-9_]{1,40}$")
    kind: CriterionKind
    label: str = Field(min_length=1, max_length=200)
    description: str = Field(default="", max_length=1000)
    indicators: list[str] = Field(default_factory=list, max_length=8)  # behavioural evidence
    must_have: bool = False
    weight: int = Field(ge=0, le=100)
    trainable: bool = False  # can be learned on the job (used for "stretch" candidates)
    check: Filters | None = None  # structured test; applied in code for must-haves

    @field_validator("check")
    @classmethod
    def _no_tags(cls, v: Filters | None) -> Filters | None:
        if v is None:
            return None
        v = v.model_copy(update={"tags": [], "pool_id": None})
        return None if v.is_empty() else v


class JobProfile(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    language: Literal["ar", "en", "fr"] = "en"
    purpose: str = Field(default="", max_length=2000)
    responsibilities: list[str] = Field(default_factory=list, max_length=20)
    location: str = Field(default="", max_length=200)
    employment_type: str = Field(default="", max_length=100)
    min_years: float | None = Field(default=None, ge=0, le=50)
    ideal_years: float | None = Field(default=None, ge=0, le=50)
    roles: list[str] = Field(default_factory=list)  # taxonomy role ids the job is about
    # Salary budget as the employer states it; shown next to stated expectations in the
    # compare room. Internal: never sent to a model and never scored.
    budget: str = Field(default="", max_length=200)
    criteria: list[Criterion] = Field(min_length=1, max_length=30)

    @model_validator(mode="after")
    def _weights(self) -> JobProfile:
        total = sum(c.weight for c in self.criteria)
        if total != 100:
            raise ValueError(f"criterion weights must sum to 100 (got {total})")
        ids = [c.id for c in self.criteria]
        if len(set(ids)) != len(ids):
            raise ValueError("criterion ids must be unique")
        return self

    def must_haves(self) -> list[Criterion]:
        return [c for c in self.criteria if c.must_have]


def knockout_filters(profile: JobProfile) -> list[tuple[Criterion, Filters]]:
    return [(c, c.check) for c in profile.must_haves() if c.check is not None]


def rebalance(weights: list[int]) -> list[int]:
    """Scale integer weights to sum to 100 (largest remainders), keeping zeros at zero."""
    total = sum(weights)
    if total <= 0:
        n = len(weights)
        return [100 // n + (1 if i < 100 % n else 0) for i in range(n)]
    raw = [w * 100 / total for w in weights]
    out = [int(x) for x in raw]
    order = sorted(range(len(raw)), key=lambda i: raw[i] - out[i], reverse=True)
    for i in order[: 100 - sum(out)]:
        out[i] += 1
    return out


# --- proxy-bias guard ------------------------------------------------------------------------

_PROXY_PATTERNS: list[tuple[str, str]] = [
    (
        "age",
        r"\b(age|aged|years old|young|younger|youthful|under \d{2}|over \d{2}|born|"
        r"graduat\w* (after|before|in|since) (19|20)\d\d|class of (19|20)\d\d|recent graduates? only|"
        r"عمر|العمر|سن|شاب|شابة|مواليد|تخرج (بعد|قبل|عام) (19|20)\d\d|âge|jeune|né)\b",
    ),
    (
        "gender",
        r"\b(male|female|man|woman|men|women|gentleman|lady|ladies|his|her|ذكر|أنثى|انثى|"
        r"رجل|امرأة|سيدة|سيدات|homme|femme)\b",
    ),
    # A nationality adjective is fine when it describes a law, market or currency
    # ("Lebanese labour law"); it is a proxy when it describes the person.
    (
        "nationality",
        r"\b(nationality|nationals? only|citizens? only|expat\w*|جنسية|الجنسية|مواطن|"
        r"nationalité|(?:lebanese|saudi|emirati|qatari|kuwaiti|jordanian|syrian|egyptian|"
        r"لبناني|سعودي|إماراتي|اماراتي)(?!\s+(?:labou?r|law|laws|market|tax|vat|"
        r"regulations?|accounting|gaap|banks?|banking|pounds?|riyals?|dirhams?|dinars?|"
        r"قانون|سوق|ضرائب|الضرائب)\b))\b",
    ),
    (
        "religion",
        r"\b(muslim|christian|sunni|shia|druze|jewish|religion|مسلم|مسيحي|سني|شيعي|"
        r"درزي|دين|religion)\b",
    ),
    (
        "marital",
        r"\b(married|unmarried|marital|number of children|has children|no children|family status|"
        r"متزوج|أعزب|اعزب|الحالة الاجتماعية|marié|célibataire)\b",
    ),
    (
        "appearance",
        r"\b(photo|picture|appearance|good[- ]looking|height and weight|attractive|صورة شخصية|"
        r"حسن المظهر|المظهر|الطول والوزن)\b",
    ),
    (
        "health",
        r"\b(good health|fit and healthy|medically fit|health condition|disability|disabled|pregnan\w*|"
        r"خال من الأمراض|لائق صحيا|إعاقة|اعاقة|حامل|handicap)\b",
    ),
    (
        "native_speaker",
        r"\b(native speaker|mother tongue|native (arabic|english|french)|"
        r"لغته الأم|لغتها الأم|اللغة الأم|langue maternelle)\b",
    ),
    (
        "neighbourhood",
        r"\b(lives? in|living in|resident of|residents? only|from the area|"
        r"يسكن في|يقطن|مقيم في منطقة|habitant)\b",
    ),
]
_COMPILED = [(code, re.compile(rx, re.IGNORECASE)) for code, rx in _PROXY_PATTERNS]


class ProxyWarning(BaseModel):
    criterion_id: str | None  # None: the warning is about the profile as a whole
    code: str  # age | gender | nationality | religion | marital | appearance | health |
    #            native_speaker | neighbourhood | max_experience
    excerpt: str


def _scan(text: str) -> list[tuple[str, str]]:
    found = []
    norm = normalize_arabic(text)
    for code, rx in _COMPILED:
        m = rx.search(text) or rx.search(norm)
        if m:
            found.append((code, m.group(0)))
    return found


def proxy_warnings(profile: JobProfile) -> list[ProxyWarning]:
    out: list[ProxyWarning] = []
    for c in profile.criteria:
        text = " ".join([c.label, c.description, *c.indicators])
        for code, excerpt in _scan(text):
            out.append(ProxyWarning(criterion_id=c.id, code=code, excerpt=excerpt))
        if c.check:
            if c.check.max_years is not None:
                out.append(
                    ProxyWarning(
                        criterion_id=c.id,
                        code="max_experience",
                        excerpt=f"≤ {c.check.max_years:g} years",
                    )
                )
            if any(lg.min_level >= 7 for lg in c.check.languages):
                out.append(ProxyWarning(criterion_id=c.id, code="native_speaker", excerpt="native"))
    text = " ".join([profile.title, profile.purpose, *profile.responsibilities])
    for code, excerpt in _scan(text):
        out.append(ProxyWarning(criterion_id=None, code=code, excerpt=excerpt))
    # one warning per (criterion, code)
    seen, unique = set(), []
    for w in out:
        if (w.criterion_id, w.code) not in seen:
            seen.add((w.criterion_id, w.code))
            unique.append(w)
    return unique
