"""Metrics computed by code from the structured profile, never by the model."""

from __future__ import annotations

import re
from datetime import date

from ..text.dates import YearMonth, is_present, parse_date
from .schema import DerivedMetrics, Experience, Gap

GAP_MONTHS = 6

_SENIORITY = [
    (
        6,
        r"\b(ceo|cfo|coo|cto|cio|chief|president|vp|vice president|managing director|general manager)\b|الرئيس التنفيذي|المدير العام|نائب الرئيس|directeur général|pdg",
    ),
    (
        5,
        r"\b(director|head of|head|partner)\b|مدير ادارة|مدير إدارة|رئيس قسم|directeur|responsable de département",
    ),
    (
        4,
        r"\b(manager|lead|principal|team lead|supervisor)\b|مدير|قائد فريق|مشرف|manager|chef de projet|chef d'équipe|responsable",
    ),
    (3, r"\b(senior|sr\.?|specialist|expert)\b|أول|خبير|senior|confirmé"),
    (
        1,
        r"\b(junior|jr\.?|assistant|associate|trainee|graduate)\b|مساعد|مبتدئ|متدرب|junior|assistant|stagiaire",
    ),
    (0, r"\b(intern|internship)\b|تدريب|stage"),
]


def seniority_level(title: str) -> int:
    t = title.lower()
    for level, rx in _SENIORITY:
        if re.search(rx, t):
            return level
    return 2  # professional, no qualifier


def _interval(exp: Experience, today: date) -> tuple[int, int] | None:
    start = parse_date(exp.start or "", today)
    if not start:
        return None
    if exp.is_current or (exp.end and is_present(exp.end)):
        end = YearMonth(today.year, today.month)
    else:
        end = parse_date(exp.end or "", today)
        if not end:
            return None
    s = start.index(default_month=1)
    e = end.index(default_month=12 if end.month is None else end.month)
    return (s, e) if e >= s else None


def _ym(index: int) -> str:
    return f"{index // 12:04d}-{index % 12 + 1:02d}"


def enrich_experiences(exps: list[Experience], today: date | None = None) -> None:
    today = today or date.today()
    for exp in exps:
        exp.seniority = seniority_level(exp.title)
        start = parse_date(exp.start or "", today)
        end = parse_date(exp.end or "", today) if exp.end else None
        exp.start_ym = (
            (f"{start.year:04d}-{start.month:02d}" if start.month else f"{start.year:04d}")
            if start
            else None
        )
        if exp.is_current:
            exp.end_ym = None
        elif end:
            exp.end_ym = f"{end.year:04d}-{end.month:02d}" if end.month else f"{end.year:04d}"
        iv = _interval(exp, today)
        exp.duration_months = (iv[1] - iv[0] + 1) if iv else None


def compute_metrics(exps: list[Experience], today: date | None = None) -> DerivedMetrics:
    today = today or date.today()
    intervals = sorted(iv for e in exps if (iv := _interval(e, today)))
    merged: list[list[int]] = []
    overlaps = 0
    for s, e in intervals:
        if merged and s <= merged[-1][1]:
            overlaps += 1
            merged[-1][1] = max(merged[-1][1], e)
        else:
            merged.append([s, e])
    total = sum(e - s + 1 for s, e in merged)
    gaps = [
        Gap(start_ym=_ym(a[1] + 1), end_ym=_ym(b[0] - 1), months=b[0] - a[1] - 1)
        for a, b in zip(merged, merged[1:], strict=False)
        if b[0] - a[1] - 1 > GAP_MONTHS
    ]
    tenures = [e.duration_months for e in exps if e.duration_months]
    points = [((iv[0]) / 12, seniority_level(e.title)) for e in exps if (iv := _interval(e, today))]
    slope = None
    if len(points) >= 2:
        mx = sum(x for x, _ in points) / len(points)
        my = sum(y for _, y in points) / len(points)
        den = sum((x - mx) ** 2 for x, _ in points)
        if den > 0:
            slope = round(sum((x - mx) * (y - my) for x, y in points) / den, 3)
    return DerivedMetrics(
        total_experience_months=total,
        roles_count=len(exps),
        average_tenure_months=round(sum(tenures) / len(tenures), 1) if tenures else None,
        longest_tenure_months=max(tenures) if tenures else None,
        progression_slope=slope,
        gaps=gaps,
        overlaps=overlaps,
        first_job_year=merged[0][0] // 12 if merged else None,
        latest_activity_year=merged[-1][1] // 12 if merged else None,
    )


def skill_recency(skill_name: str, exps: list[Experience], today: date | None = None) -> int | None:
    """Latest year a skill appears in a role's title, responsibilities or achievements."""
    today = today or date.today()
    needle = skill_name.lower()
    years = []
    for e in exps:
        blob = " ".join([e.title, *e.responsibilities, *e.achievements]).lower()
        if needle and needle in blob and (iv := _interval(e, today)):
            years.append(iv[1] // 12)
    return max(years) if years else None
