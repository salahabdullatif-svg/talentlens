"""Consistency flags, computed by code from the stored profile (Section 3.4).

Flags are things a recruiter may want to ask about. They are shown for review next to the
card and never change any score: a gap can be study, care or a regional crisis, an overlap
is normal for consultants and part-time work.
"""

from __future__ import annotations

from datetime import date
from typing import Literal

from pydantic import BaseModel

from ..extraction.derived import _interval
from ..extraction.schema import CandidateProfile
from ..taxonomy import load_taxonomy, tokens

FlagKind = Literal["overlap", "gap", "title_jump", "unsupported_skill"]

# An overlap shorter than this is a handover, not concurrent jobs.
OVERLAP_MIN_MONTHS = 3
# Seniority levels (0 intern … 6 executive) gained between consecutive roles within
# JUMP_WINDOW months that count as a sudden jump worth asking about.
JUMP_LEVELS = 2
JUMP_WINDOW = 18


class Flag(BaseModel):
    kind: FlagKind
    months: int | None = None
    start_ym: str | None = None
    end_ym: str | None = None
    items: list[str] = []  # what the flag is about: titles, skill names
    evidence: list[str] = []  # quotes from the CV (already located in the stored profile)


def _ym(index: int) -> str:
    return f"{index // 12:04d}-{index % 12 + 1:02d}"


def consistency_flags(profile: CandidateProfile, today: date | None = None) -> list[Flag]:
    today = today or date.today()
    flags: list[Flag] = []
    exps = [(e, iv) for e in profile.experiences if (iv := _interval(e, today))]

    for i, (a, ia) in enumerate(exps):
        for b, ib in exps[i + 1 :]:
            start, end = max(ia[0], ib[0]), min(ia[1], ib[1])
            months = end - start + 1
            if months >= OVERLAP_MIN_MONTHS:
                flags.append(
                    Flag(
                        kind="overlap",
                        months=months,
                        start_ym=_ym(start),
                        end_ym=_ym(end),
                        items=[a.title, b.title],
                        evidence=[a.evidence, b.evidence],
                    )
                )

    for g in profile.derived.gaps:
        flags.append(Flag(kind="gap", months=g.months, start_ym=g.start_ym, end_ym=g.end_ym))

    ordered = sorted(exps, key=lambda x: x[1][0])
    for (prev, ip), (cur, ic) in zip(ordered, ordered[1:], strict=False):
        if prev.seniority is None or cur.seniority is None:
            continue
        if cur.seniority - prev.seniority >= JUMP_LEVELS and ic[0] - ip[0] <= JUMP_WINDOW:
            flags.append(
                Flag(
                    kind="title_jump",
                    months=ic[0] - ip[0],
                    start_ym=_ym(ip[0]),
                    end_ym=_ym(ic[0]),
                    items=[prev.title, cur.title],
                    evidence=[prev.evidence, cur.evidence],
                )
            )

    unsupported = _unsupported_skills(profile)
    if unsupported:
        flags.append(
            Flag(
                kind="unsupported_skill",
                items=[s.name for s in unsupported],
                evidence=list(dict.fromkeys(s.evidence for s in unsupported))[:3],
            )
        )
    return flags


def _unsupported_skills(profile: CandidateProfile):
    """Hard skills and tools that no role, project, certification or degree mentions.
    Matching is on normalized words and taxonomy aliases, so "Python" is supported by
    "built ETL jobs in python" and "بايثون" alike. Soft skills are never flagged."""
    if not profile.experiences:
        return []  # nothing to compare against (e.g. a fresh graduate's CV)
    tax = load_taxonomy()
    context: list[str] = []
    for e in profile.experiences:
        context += [e.title, *(e.responsibilities or []), *(e.achievements or []), e.evidence]
    for coll in (profile.projects, profile.certifications, profile.awards, profile.volunteering):
        for it in coll:
            context += [getattr(it, "title", None) or getattr(it, "name", ""), it.evidence]
            context.append(getattr(it, "description", None) or "")
    for ed in profile.education:
        context += [ed.degree, ed.field or ""]
    ctx_tokens = tokens(" ".join(context))
    ctx_words = set(ctx_tokens)
    ctx_skills = {h.target for h in tax.skill_index.find(ctx_tokens)}

    out = []
    for s in profile.skills:
        if s.category == "soft":
            continue
        ids = {h.target for h in tax.skill_index.find(s.name)}
        if ids and ids & ctx_skills:
            continue
        words = [w for w in tokens(s.name) if len(w) > 1]
        if words and all(w in ctx_words for w in words):
            continue
        out.append(s)
    return out
