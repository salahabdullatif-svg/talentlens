"""AI interview kit (Section 3.9): questions aimed at one candidate's gaps and claims for one
job, what a strong answer looks like, and a structured scorecard with anchored levels.

Code decides what to probe (gaps and unverified evidence from the latest match, consistency
flags, must-haves) and passes it as focus points; the model writes the questions. Quotes are
located in the CV, unknown criteria are dropped, and every question is screened in code for
protected topics (age, family, religion…), which are removed and counted."""

from __future__ import annotations

import io
import json
import re
from datetime import date
from typing import Any, Literal

from pydantic import BaseModel, Field

from .. import audit
from ..cards.card import _NAME_TOKEN, facts_block, load_source
from ..cards.consistency import consistency_flags
from ..db.database import Database
from ..errors import EngineError
from ..extraction.identity import deidentify
from ..extraction.schema import CandidateProfile
from ..extraction.spans import SpanLocator
from ..jobs import compare
from ..jobs import store as jobs
from ..jobs.match import criteria_block
from ..jobs.profile import JobProfile, _scan
from ..library.store import new_id
from ..llm.provider import ModelTier
from ..text.arabic import normalize_arabic
from .pipeline import NotFound

PROMPT_NAME = "interview_kit"
PROMPT_VERSION = 1
MAX_QUESTIONS = 14
LEVELS = (1, 2, 3, 4)
RECOMMENDATIONS = ("strong_yes", "yes", "no", "strong_no")
_LANGUAGE_NAME = {"ar": "Arabic (Modern Standard)", "en": "English", "fr": "French"}
_WORD = {"ar": "المرشح", "en": "the candidate", "fr": "le candidat"}

# Questions an interviewer must not ask (in addition to the job-wording proxy patterns).
_INTERVIEW_PATTERNS = re.compile(
    r"\b(how old|your age|year of birth|date of birth|born in|where were you born|married|"
    r"husband|wife|children|kids|pregnan\w*|plan(s|ning)? (to|for) (a )?(family|children)|"
    r"religio\w*|church|mosque|pray|sect|nationality|citizenship|passport|ethnic\w*|"
    r"disabilit\w*|health condition|medical history|"
    r"كم عمرك|عمرك|سنة الميلاد|تاريخ الميلاد|متزوج|متزوجة|زوجك|زوجتك|أطفال|اولاد|أولاد|حامل|"
    r"دينك|ديانتك|طائفتك|طائفة|جنسيتك|الجنسية|إعاقة|حالتك الصحية)\b",
    re.IGNORECASE,
)


class KitValidation(EngineError):
    status_code = 422
    code = "invalid_scorecard"


class KitQuestion(BaseModel):
    criterion_id: str
    focus: Literal["gap", "claim", "flag", "core"]
    question: str = Field(max_length=600)
    why: str = Field(default="", max_length=400)
    quote: str = Field(default="", max_length=300)
    strong_answer: str = Field(max_length=800)
    red_flags: list[str] = Field(default_factory=list, max_length=4)
    follow_ups: list[str] = Field(default_factory=list, max_length=3)


class KitAnchor(BaseModel):
    criterion_id: str
    level_1: str = Field(max_length=300)
    level_2: str = Field(max_length=300)
    level_3: str = Field(max_length=300)
    level_4: str = Field(max_length=300)


class KitOutput(BaseModel):
    questions: list[KitQuestion] = Field(max_length=20)
    scorecard: list[KitAnchor] = Field(max_length=30)
    interviewer_notes: str = Field(default="", max_length=1000)
    confidence: float = 0.5


def protected_topic(text: str) -> str | None:
    """The protected topic a question touches, if any (checked in code)."""
    m = _INTERVIEW_PATTERNS.search(text) or _INTERVIEW_PATTERNS.search(normalize_arabic(text))
    if m:
        return m.group(0)
    found = _scan(text)
    # "Native speaker" and neighbourhood words are proxies in adverts; in a question they are
    # still off limits.
    return found[0][1] if found else None


def focus_points(
    profile: JobProfile, result: dict[str, Any] | None, flags: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """What the interview should probe, computed in code."""
    points: list[dict[str, Any]] = []
    scores = (result or {}).get("criteria", {})
    for c in profile.criteria:
        s = scores.get(c.id)
        if s is None:
            points.append({"criterion_id": c.id, "focus": "core",
                           "detail": "not evaluated yet" + (" (must-have)" if c.must_have else "")})  # fmt: skip
            continue
        if s.get("insufficient_evidence") or s.get("score", 0) <= 1:
            points.append({"criterion_id": c.id, "focus": "gap",
                           "detail": f"score {s.get('score', 0)}/4"
                           + (", not enough evidence" if s.get("insufficient_evidence") else "")
                           + (" (must-have)" if c.must_have else "")})  # fmt: skip
        elif s.get("unsupported") or any(not e.get("verified") for e in s.get("evidence", [])):
            points.append({"criterion_id": c.id, "focus": "claim",
                           "detail": f"score {s['score']}/4 rests on a claim that could not be "
                           "verified in the CV"})  # fmt: skip
        elif s.get("score", 0) >= 3:
            points.append({"criterion_id": c.id, "focus": "claim",
                           "detail": f"strong claim (score {s['score']}/4): ask for a concrete "
                           "example to confirm depth"})  # fmt: skip
    for f in flags:
        points.append({"criterion_id": "", "focus": "flag", "detail": _flag_text(f)})
    return points


def _flag_text(f: dict[str, Any]) -> str:
    parts = [f["kind"]]
    if f.get("start_ym"):
        parts.append(f"{f['start_ym']}..{f.get('end_ym') or ''}")
    if f.get("months"):
        parts.append(f"{f['months']} months")
    if f.get("items"):
        parts.append(", ".join(f["items"][:4]))
    return " · ".join(parts)


def _points_block(profile: JobProfile, points: list[dict[str, Any]]) -> str:
    labels = {c.id: c.label for c in profile.criteria}
    lines = ["Focus points computed by code (probe these first):"]
    for p in points:
        where = (
            f"[{p['criterion_id']}] {labels.get(p['criterion_id'], '')}"
            if p["criterion_id"]
            else "[general]"
        )
        lines.append(f"- {p['focus']} {where}: {p['detail']}")
    return "\n".join(lines)


def build(
    profile: JobProfile,
    out: KitOutput,
    restore,
    locator: SpanLocator,
    language: str,
) -> dict[str, Any]:
    word = _WORD.get(language, "the candidate")
    known = {c.id for c in profile.criteria}

    def text(v: str) -> str:
        return restore(_NAME_TOKEN.sub(word, v)).strip()

    questions, removed = [], []
    for q in out.questions[:MAX_QUESTIONS]:
        if q.criterion_id not in known and q.focus != "flag":
            continue
        body = text(q.question)
        topic = protected_topic(" ".join([body, *q.follow_ups]))
        if topic:
            removed.append({"criterion_id": q.criterion_id, "topic": topic})
            continue
        quote = restore(q.quote).strip()
        span = locator.locate(quote) if quote else None
        questions.append(
            {
                "criterion_id": q.criterion_id if q.criterion_id in known else "",
                "focus": q.focus,
                "question": body,
                "why": text(q.why),
                "quote": quote if span else "",
                "quote_span": span.model_dump() if span else None,
                "quote_dropped": bool(quote) and span is None,
                "strong_answer": text(q.strong_answer),
                "red_flags": [text(r) for r in q.red_flags],
                "follow_ups": [text(f) for f in q.follow_ups],
            }
        )
    anchors = {a.criterion_id: a for a in out.scorecard if a.criterion_id in known}
    scorecard = []
    for c in profile.criteria:
        a = anchors.get(c.id)
        scorecard.append(
            {
                "criterion_id": c.id,
                "label": c.label,
                "weight": c.weight,
                "must_have": c.must_have,
                "anchors": {str(i): text(getattr(a, f"level_{i}")) for i in LEVELS} if a else None,
            }
        )
    return {
        "questions": questions,
        "scorecard": scorecard,
        "removed_questions": removed,
        "interviewer_notes": text(out.interviewer_notes),
        "confidence": max(0.0, min(1.0, out.confidence)),
    }


def create(
    db: Database,
    llm,
    prompt,
    job_id: str,
    candidate_id: str,
    *,
    language: str,
    use_cache: bool = True,
    today: date | None = None,
) -> dict[str, Any]:
    today = today or date.today()
    job = jobs.get_job(db, job_id)
    profile = JobProfile.model_validate(job["profile"])
    row = db.query_one(
        "SELECT c.current_version_id, v.profile_json FROM candidates c"
        " JOIN candidate_versions v ON v.id = c.current_version_id"
        " WHERE c.id = ? AND c.deleted_at IS NULL",
        (candidate_id,),
    )
    if not row:
        raise NotFound("Candidate not found.")
    cand = CandidateProfile.model_validate_json(row["profile_json"])
    source = load_source(db, row["current_version_id"], cand)
    deid = deidentify(source.text)
    res = compare._latest_result(db, job["current_version_id"], candidate_id)
    result = json.loads(res["result_json"]) if res and res.get("result_json") else None
    flags = [f.model_dump() for f in consistency_flags(cand, today)]
    points = focus_points(profile, result, flags)
    suffix = "\n\n".join(
        [
            criteria_block(profile),
            facts_block(cand, today),
            _points_block(profile, points),
            f"Output language: {_LANGUAGE_NAME.get(language, 'English')}.",
        ]
    )
    out = llm.run(
        operation=PROMPT_NAME,
        prompt=prompt,
        data=deid.sanitized,
        output_model=KitOutput,
        tier=ModelTier.DEEP,
        max_tokens=8000,
        system_suffix=suffix,
        use_cache=use_cache,
    )
    kit = build(profile, out.value, deid.sanitized.restore, SpanLocator(source), language)
    kit["focus_points"] = points
    kit["meta"] = {"model": out.model, "prompt": out.prompt_name, "prompt_version":
                   out.prompt_version, "at": out.at, "cached": out.cached,
                   "job_version": job["version"]}  # fmt: skip
    kid = new_id()
    db.execute(
        "INSERT INTO interview_kits (id, job_id, job_version_id, candidate_id, cv_version_id,"
        " kit_json, language, ai_run_id) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (kid, job_id, job["current_version_id"], candidate_id, row["current_version_id"],
         json.dumps(kit, ensure_ascii=False), language, out.run_id),
    )  # fmt: skip
    audit.record(db, "kit.created", entity_type="candidate", entity_id=candidate_id,
                 details={"job_id": job_id, "removed": len(kit["removed_questions"])})  # fmt: skip
    return get(db, kid)


def _view(db: Database, row) -> dict[str, Any]:
    return {
        "id": row["id"],
        "job_id": row["job_id"],
        "candidate_id": row["candidate_id"],
        "language": row["language"],
        "ai_run_id": row["ai_run_id"],
        "created_at": row["created_at"],
        "stale": row["job_version_id"] != row["current_version_id"],
        "title": row["title"],
        **json.loads(row["kit_json"]),
        "scorecards": scorecards(db, row["id"]),
    }


_SELECT = (
    "SELECT k.*, j.title, j.current_version_id FROM interview_kits k"
    " JOIN job_profiles j ON j.id = k.job_id"
)


def get(db: Database, kit_id: str) -> dict[str, Any]:
    row = db.query_one(_SELECT + " WHERE k.id = ?", (kit_id,))
    if not row:
        raise NotFound("Interview kit not found.")
    return _view(db, row)


def for_candidate(db: Database, candidate_id: str, job_id: str | None = None) -> list[dict]:
    where, params = "k.candidate_id = ?", [candidate_id]
    if job_id:
        where += " AND k.job_id = ?"
        params.append(job_id)
    return [_view(db, r) for r in db.query(_SELECT + f" WHERE {where} ORDER BY k.created_at DESC",
                                           tuple(params))]  # fmt: skip


# --- scorecards -----------------------------------------------------------------------------


def scorecards(db: Database, kit_id: str) -> list[dict[str, Any]]:
    out = []
    for r in db.query("SELECT * FROM scorecards WHERE kit_id = ? ORDER BY created_at", (kit_id,)):
        d = dict(r)
        d["ratings"] = json.loads(d.pop("ratings_json"))
        out.append(d)
    return out


def score_summary(kit: dict[str, Any], ratings: dict[str, dict[str, Any]]) -> float | None:
    """Weighted 0-100 from the interviewer's 1-4 ratings over the rated criteria."""
    num = den = 0.0
    for row in kit["scorecard"]:
        r = ratings.get(row["criterion_id"])
        if r and r.get("level") in LEVELS:
            num += row["weight"] * (r["level"] - 1) / 3
            den += row["weight"]
    return round(num / den * 100, 1) if den else None


def save_scorecard(
    db: Database,
    kit_id: str,
    *,
    interviewer: str,
    ratings: dict[str, dict[str, Any]],
    recommendation: str | None,
    summary: str,
    scorecard_id: str | None = None,
) -> dict[str, Any]:
    kit = get(db, kit_id)
    interviewer = interviewer.strip()[:120]
    if not interviewer:
        raise KitValidation("Write the interviewer's name.")
    if recommendation is not None and recommendation not in RECOMMENDATIONS:
        raise KitValidation("Unknown recommendation.")
    known = {r["criterion_id"] for r in kit["scorecard"]}
    clean: dict[str, dict[str, Any]] = {}
    for cid, r in ratings.items():
        if cid not in known:
            continue
        level = r.get("level")
        if level is not None and level not in LEVELS:
            raise KitValidation("Ratings go from 1 to 4.")
        clean[cid] = {"level": level, "comment": str(r.get("comment") or "")[:1000]}
    payload = (interviewer, json.dumps(clean, ensure_ascii=False), recommendation, summary[:4000])
    if scorecard_id:
        if not db.query_one("SELECT 1 AS ok FROM scorecards WHERE id = ? AND kit_id = ?",
                            (scorecard_id, kit_id)):  # fmt: skip
            raise NotFound("Scorecard not found.")
        db.execute(
            "UPDATE scorecards SET interviewer = ?, ratings_json = ?, recommendation = ?,"
            " summary = ?, updated_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now') WHERE id = ?",
            (*payload, scorecard_id),
        )
        sid = scorecard_id
    else:
        sid = new_id()
        db.execute(
            "INSERT INTO scorecards (id, kit_id, candidate_id, interviewer, ratings_json,"
            " recommendation, summary) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (sid, kit_id, kit["candidate_id"], *payload),
        )
    card = next(s for s in scorecards(db, kit_id) if s["id"] == sid)
    card["score"] = score_summary(kit, card["ratings"])
    return card


# --- Word export ----------------------------------------------------------------------------

_DOCX_TEXT = {
    "ar": {"title": "دليل المقابلة", "q": "الأسئلة", "why": "لماذا", "quote": "من السيرة",
           "strong": "الإجابة القوية", "red": "إشارات تحذير", "follow": "أسئلة متابعة",
           "card": "بطاقة التقييم", "crit": "المعيار", "notes": "ملاحظات للمقابل",
           "focus": {"gap": "فجوة", "claim": "ادعاء", "flag": "ملاحظة اتساق", "core": "أساسي"},
           "footer": "أُعدّ بالذكاء الاصطناعي من أدلة السيرة؛ القرار للإنسان. لا تسأل عن العمر أو"
                     " الحالة العائلية أو الدين أو الجنسية أو الصحة."},
    "en": {"title": "Interview kit", "q": "Questions", "why": "Why", "quote": "From the CV",
           "strong": "Strong answer", "red": "Red flags", "follow": "Follow-ups",
           "card": "Scorecard", "crit": "Criterion", "notes": "Notes for the interviewer",
           "focus": {"gap": "Gap", "claim": "Claim", "flag": "Consistency", "core": "Core"},
           "footer": "Drafted by AI from evidence in the CV; a person decides. Do not ask about"
                     " age, family, religion, nationality or health."},
}  # fmt: skip


def to_docx(kit: dict[str, Any], candidate_label: str) -> bytes:
    from docx import Document
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from docx.shared import Pt

    lang = "ar" if kit["language"] == "ar" else "en"
    t = _DOCX_TEXT[lang]
    rtl = lang == "ar"
    doc = Document()

    def para(text: str, style: str | None = None, bold: bool = False):
        p = doc.add_paragraph(style=style) if style else doc.add_paragraph()
        run = p.add_run(text)
        run.bold = bold
        if rtl:
            p.paragraph_format.alignment = 2  # right
            p._p.get_or_add_pPr().append(OxmlElement("w:bidi"))
            run._r.get_or_add_rPr().append(OxmlElement("w:rtl"))
        return p

    def heading(text: str, level: int):
        h = doc.add_heading(level=level)
        h.add_run(text)
        if rtl:
            h.paragraph_format.alignment = 2
            h._p.get_or_add_pPr().append(OxmlElement("w:bidi"))

    heading(f"{t['title']} — {kit['title']}", 1)
    para(candidate_label)
    heading(t["q"], 2)
    labels = {r["criterion_id"]: r["label"] for r in kit["scorecard"]}
    for i, q in enumerate(kit["questions"], 1):
        tag = t["focus"][q["focus"]] + (
            f" · {labels[q['criterion_id']]}" if q["criterion_id"] else ""
        )
        para(f"{i}. {q['question']}", bold=True)
        para(f"[{tag}] {t['why']}: {q['why']}")
        if q["quote"]:
            para(f"{t['quote']}: «{q['quote']}»")
        para(f"{t['strong']}: {q['strong_answer']}")
        if q["red_flags"]:
            para(f"{t['red']}: " + " · ".join(q["red_flags"]))
        if q["follow_ups"]:
            para(f"{t['follow']}: " + " · ".join(q["follow_ups"]))
    heading(t["card"], 2)
    table = doc.add_table(rows=1, cols=5)
    table.style = "Table Grid"
    if rtl:
        tbl_pr = table._tbl.tblPr
        bidi = OxmlElement("w:bidiVisual")
        bidi.set(qn("w:val"), "1")
        tbl_pr.append(bidi)
    for cell, text in zip(table.rows[0].cells, [t["crit"], "1", "2", "3", "4"], strict=True):
        cell.text = text
    for row in kit["scorecard"]:
        cells = table.add_row().cells
        cells[0].text = f"{row['label']} ({row['weight']}%)"
        for i in LEVELS:
            cells[i].text = (row["anchors"] or {}).get(str(i), "")
    for r in table.rows:
        for c in r.cells:
            for p in c.paragraphs:
                for run in p.runs:
                    run.font.size = Pt(8.5)
    if kit["interviewer_notes"]:
        heading(t["notes"], 2)
        para(kit["interviewer_notes"])
    para(t["footer"])
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()
