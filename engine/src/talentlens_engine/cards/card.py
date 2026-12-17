"""Candidate Intelligence Card (Section 3.4): a role-independent reading of one profile.

- The model rates six dimensions on anchored 0-4 scales (prompt `general_profile`) and
  quotes the CV for every rating and point. It sees the de-identified CV text and
  code-computed facts; never identifiers or protected attributes.
- The overall score is computed here from fixed, visible weights. Dimensions the model
  could not rate are left out and the weights renormalised; nothing is penalised for
  missing information.
- Every quote is located in the original text by code. Unverified quotes are marked.
- Consistency flags (consistency.py) are shown separately and never affect the score.
- The card informs a human; it never rejects anyone.
"""

from __future__ import annotations

import json
import re
from datetime import date
from typing import Any, Literal

from pydantic import BaseModel, Field

from ..db.database import Database
from ..errors import EngineError
from ..extraction.identity import deidentify
from ..extraction.schema import CandidateProfile
from ..extraction.spans import SpanLocator
from ..ingest.model import ExtractedDocument, Page
from ..library.store import new_id, now
from ..llm.provider import ModelTier
from .consistency import consistency_flags

PROMPT_NAME = "general_profile"
PROMPT_VERSION = 1
RUBRIC_VERSION = 1
MAX_TOKENS = 6000

Dimension = Literal[
    "career_progression",
    "achievement_density",
    "skill_depth_recency",
    "education_fit",
    "stability",
    "cv_quality",
]
WEIGHTS: dict[str, int] = {
    "career_progression": 20,
    "achievement_density": 20,
    "skill_depth_recency": 20,
    "education_fit": 10,
    "stability": 15,
    "cv_quality": 15,
}
_NAME_TOKEN = re.compile(r"\[\[NAME_\d+\]\]")
_CANDIDATE_WORD = {"ar": "المرشح", "en": "the candidate"}
_LANGUAGE_NAME = {"ar": "Arabic (Modern Standard)", "en": "English"}


# --- what the model returns ---------------------------------------------------------------


class DimensionRating(BaseModel):
    score: int = Field(ge=0, le=4, description="Anchored rating 0-4")
    insufficient_evidence: bool
    rationale: str = Field(description="One or two sentences tied to the anchors")
    evidence: list[str] = Field(description="1-3 verbatim quotes from the CV")


class Ratings(BaseModel):
    career_progression: DimensionRating
    achievement_density: DimensionRating
    skill_depth_recency: DimensionRating
    education_fit: DimensionRating
    stability: DimensionRating
    cv_quality: DimensionRating


class Point(BaseModel):
    point: str
    evidence: list[str] = Field(description="1-3 verbatim quotes from the CV")


class CardOutput(BaseModel):
    ratings: Ratings
    executive_summary: list[str] = Field(description="At most five short lines")
    narrative: str
    strengths: list[Point]
    development_areas: list[Point] = Field(description="Phrased as things to verify")
    confidence: float = Field(description="0..1, how well the CV supports this card")
    notes: list[str]


# --- input -------------------------------------------------------------------------------


def profile_text(p: CandidateProfile) -> str:
    """A readable CV rebuilt from a profile, for candidates entered by hand (no file)."""
    lines: list[str] = []
    if p.headline:
        lines.append(p.headline)
    for e in p.experiences:
        when = f"{e.start or '?'} - {'Present' if e.is_current else (e.end or '?')}"
        lines.append(f"{e.title} - {e.employer or ''} ({when})".replace(" -  (", " ("))
        lines += [f"• {r}" for r in e.responsibilities]
        lines += [f"• {a}" for a in e.achievements]
    for ed in p.education:
        lines.append(" - ".join(x for x in (ed.degree, ed.field, ed.institution, ed.end) if x))
    if p.skills:
        lines.append("Skills: " + ", ".join(s.name for s in p.skills))
    if p.languages:
        lines.append(
            "Languages: "
            + ", ".join(f"{lg.language} {lg.level_as_written or ''}".strip() for lg in p.languages)
        )
    for c in p.certifications:
        lines.append(" - ".join(x for x in (c.name, c.issuer, c.date) if x))
    for coll in (p.projects, p.awards, p.publications, p.volunteering):
        for it in coll:
            lines.append(" - ".join(x for x in (it.title, it.description) if x))
    return "\n".join(lines)


def facts_block(p: CandidateProfile, today: date) -> str:
    d = p.derived
    gaps = ", ".join(f"{g.start_ym}..{g.end_ym} ({g.months} months)" for g in d.gaps) or "none"
    return "\n".join(
        [
            "Facts computed by code (use as given):",
            f"- today: {today.isoformat()}",
            f"- total experience: {d.total_experience_months} months",
            f"- roles: {d.roles_count}",
            f"- average tenure: {d.average_tenure_months or 'n/a'} months;"
            f" longest: {d.longest_tenure_months or 'n/a'} months",
            f"- progression: {d.progression_slope if d.progression_slope is not None else 'n/a'}"
            " seniority levels per year",
            f"- gaps over 6 months: {gaps}",
            f"- overlapping roles: {d.overlaps}",
            f"- latest activity year: {d.latest_activity_year or 'n/a'}",
        ]
    )


def load_source(db: Database, version_id: str, profile: CandidateProfile) -> ExtractedDocument:
    """The original CV text of this version, or the profile rendered as text."""
    row = db.query_one(
        "SELECT d.pages_json, d.file_type FROM candidate_versions v"
        " JOIN documents d ON d.id = v.document_id WHERE v.id = ?",
        (version_id,),
    )
    if row and row["pages_json"]:
        pages = [Page.model_validate(p) for p in json.loads(row["pages_json"])]
        if any(p.text.strip() for p in pages):
            return ExtractedDocument(file_type=row["file_type"] or "text", pages=pages)
    return ExtractedDocument(
        file_type="profile", pages=[Page(number=1, text=profile_text(profile), method="text")]
    )


# --- scoring -------------------------------------------------------------------------------


def overall_score(ratings: dict[str, dict[str, Any]]) -> float | None:
    rated = {k: v for k, v in ratings.items() if not v["insufficient_evidence"]}
    total_w = sum(WEIGHTS[k] for k in rated)
    if not total_w:
        return None
    return round(sum(WEIGHTS[k] * v["score"] / 4 for k, v in rated.items()) / total_w * 100, 1)


# --- running -------------------------------------------------------------------------------


class CardInProgress(EngineError):
    status_code = 409
    code = "card_in_progress"


def start_card(db: Database, candidate_id: str) -> dict[str, Any]:
    """Create the 'running' row for the candidate's current version."""
    c = db.query_one(
        "SELECT current_version_id FROM candidates WHERE id = ? AND deleted_at IS NULL",
        (candidate_id,),
    )
    if not c or not c["current_version_id"]:
        from ..api.routes_library import NotFound

        raise NotFound("Candidate not found.")
    running = db.query_one(
        "SELECT id FROM candidate_cards WHERE candidate_id = ? AND status = 'running'",
        (candidate_id,),
    )
    if running:
        raise CardInProgress("A card is already being generated for this candidate.")
    card_id = new_id()
    db.execute(
        "INSERT INTO candidate_cards (id, candidate_id, version_id, status, prompt_name,"
        " prompt_version, rubric_version) VALUES (?, ?, ?, 'running', ?, ?, ?)",
        (
            card_id,
            candidate_id,
            c["current_version_id"],
            PROMPT_NAME,
            PROMPT_VERSION,
            RUBRIC_VERSION,
        ),
    )
    return {"id": card_id, "version_id": c["current_version_id"]}


def generate_card(
    db: Database,
    llm,
    prompt,
    card_id: str,
    *,
    language: str = "ar",
    use_cache: bool = True,
    today: date | None = None,
) -> None:
    """Fill a 'running' card. Errors are stored on the card, never raised to a thread."""
    today = today or date.today()
    try:
        row = db.query_one(
            "SELECT k.version_id, v.profile_json FROM candidate_cards k"
            " JOIN candidate_versions v ON v.id = k.version_id WHERE k.id = ?",
            (card_id,),
        )
        if not row:
            return  # the candidate was erased meanwhile
        profile = CandidateProfile.model_validate_json(row["profile_json"])
        source = load_source(db, row["version_id"], profile)
        deid = deidentify(source.text)
        suffix = "\n\n".join(
            [
                facts_block(profile, today),
                f"Output language: {_LANGUAGE_NAME.get(language, 'English')}.",
            ]
        )
        result = llm.run(
            operation=PROMPT_NAME,
            prompt=prompt,
            data=deid.sanitized,
            output_model=CardOutput,
            tier=ModelTier.DEEP,
            max_tokens=MAX_TOKENS,
            system_suffix=suffix,
            use_cache=use_cache,
        )
        card = build_card(result.value, deid.sanitized.restore, SpanLocator(source), language)
        card["flags"] = [f.model_dump() for f in consistency_flags(profile, today)]
        card["source"] = "document" if source.file_type != "profile" else "profile"
        db.execute(
            "UPDATE candidate_cards SET status = 'done', model = ?, ai_run_id = ?, cached = ?,"
            " card_json = ?, score = ?, confidence = ?, updated_at = ? WHERE id = ?",
            (
                result.model,
                result.run_id,
                int(result.cached),
                json.dumps(card, ensure_ascii=False),
                card["score"],
                card["confidence"],
                now(),
                card_id,
            ),
        )
    except Exception as e:  # stored for the UI; the thread must not die silently
        code = e.code if isinstance(e, EngineError) else "card_failed"
        message = e.message if isinstance(e, EngineError) else "The card could not be generated."
        try:
            db.execute(
                "UPDATE candidate_cards SET status = 'failed', error_code = ?, error_message = ?,"
                " updated_at = ? WHERE id = ?",
                (code, message, now(), card_id),
            )
        except Exception:
            pass  # the vault was locked meanwhile


def build_card(out: CardOutput, restore, locator: SpanLocator, language: str) -> dict[str, Any]:
    """Model output → stored card: identifiers restored (except the name, which stays
    neutral so blind mode holds), every quote located, score computed."""
    word = _CANDIDATE_WORD.get(language, "the candidate")
    stats = {"total": 0, "found": 0}

    def text(value: str) -> str:
        return restore(_NAME_TOKEN.sub(word, value))

    def quotes(values: list[str]) -> list[dict[str, Any]]:
        out_q = []
        for q in values[:3]:
            original = restore(q)
            span = locator.locate(original)
            stats["total"] += 1
            stats["found"] += span is not None
            out_q.append(
                {
                    "quote": _NAME_TOKEN.sub("…", original) if span is None else original,
                    "span": span.model_dump() if span else None,
                    "verified": span is not None,
                }
            )
        return out_q

    ratings: dict[str, dict[str, Any]] = {}
    for dim in WEIGHTS:
        r: DimensionRating = getattr(out.ratings, dim)
        ratings[dim] = {
            "score": r.score,
            "insufficient_evidence": r.insufficient_evidence,
            "weight": WEIGHTS[dim],
            "rationale": text(r.rationale),
            "evidence": quotes(r.evidence),
        }
    card = {
        "ratings": ratings,
        "executive_summary": [text(s) for s in out.executive_summary[:5]],
        "narrative": text(out.narrative),
        "strengths": [
            {"point": text(p.point), "evidence": quotes(p.evidence)} for p in out.strengths
        ],
        "development_areas": [
            {"point": text(p.point), "evidence": quotes(p.evidence)} for p in out.development_areas
        ],
        "notes": [text(n) for n in out.notes],
        "model_confidence": max(0.0, min(1.0, out.confidence)),
        "evidence_total": stats["total"],
        "evidence_found": stats["found"],
        "weights": WEIGHTS,
        "rubric_version": RUBRIC_VERSION,
        "language": language,
    }
    card["score"] = overall_score(ratings)
    found = stats["found"] / stats["total"] if stats["total"] else 0.0
    card["confidence"] = round(0.5 * card["model_confidence"] + 0.5 * found, 3)
    return card


def card_view(db: Database, candidate_id: str, today: date | None = None) -> dict[str, Any]:
    """Latest card, its history, and the live consistency flags of the current version."""
    c = db.query_one(
        "SELECT c.current_version_id, v.profile_json FROM candidates c"
        " JOIN candidate_versions v ON v.id = c.current_version_id"
        " WHERE c.id = ? AND c.deleted_at IS NULL",
        (candidate_id,),
    )
    if not c:
        from ..api.routes_library import NotFound

        raise NotFound("Candidate not found.")
    rows = db.query(
        "SELECT id, version_id, status, prompt_version, rubric_version, model, cached, score,"
        " confidence, error_code, error_message, created_at, updated_at, card_json"
        " FROM candidate_cards WHERE candidate_id = ? ORDER BY created_at DESC, id DESC",
        (candidate_id,),
    )
    latest = None
    if rows:
        latest = dict(rows[0])
        raw = latest.pop("card_json")
        latest["card"] = json.loads(raw) if raw else None
        latest["stale"] = latest["version_id"] != c["current_version_id"]
    history = [{k: v for k, v in r.items() if k != "card_json"} for r in rows[1:]]
    profile = CandidateProfile.model_validate_json(c["profile_json"])
    return {
        "latest": latest,
        "history": history,
        "flags": [f.model_dump() for f in consistency_flags(profile, today)],
        "weights": WEIGHTS,
    }
