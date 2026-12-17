"""Decision memo (Section 3.7): a one-page recommendation for the hiring manager.

The model sees only a structured, de-identified brief built from the comparison (labels #1..#5,
code-computed scores and tiers, per-criterion rationales, risks picked by code, the tie-breaker
verdicts) — never a CV, a name or a salary. It writes the reasoning; code adds the evidence
trail (verified quotes from the stored evaluations) and puts names back only when the memo is
rendered, so blind mode applies to exports too. The recruiter may name their pick; the memo then
argues for or against it. Either way the decision is the human's.
"""

from __future__ import annotations

import html
import io
import json
import re
from pathlib import Path
from typing import Any

from pydantic import BaseModel

from ..db.database import Database
from ..errors import EngineError
from ..library.store import new_id
from ..llm.provider import ModelTier
from ..privacy.redact import Sanitizer
from . import compare, store

PROMPT_NAME = "decision_memo"
PROMPT_VERSION = 1
_LANGUAGE_NAME = {"ar": "Arabic (Modern Standard)", "en": "English", "fr": "French"}


class EvaluateFirst(EngineError):
    status_code = 422
    code = "evaluate_first"


class MemoOutput(BaseModel):
    recommended: str  # a label such as "#2", or "none"
    headline: str
    reasoning: list[str]
    risks: list[str]
    next_steps: list[str]
    confidence: float


_TEXT = {
    "ar": {
        "title": "مذكرة قرار",
        "job": "الوظيفة",
        "version": "الإصدار",
        "date": "التاريخ",
        "candidates": "المرشحون",
        "score": "النتيجة",
        "tier": "الفئة",
        "availability": "التوفر",
        "salary": "الراتب المتوقع",
        "budget": "الميزانية",
        "recommendation": "التوصية",
        "reasoning": "الأسباب",
        "risks": "المخاطر",
        "next": "الخطوات التالية",
        "evidence": "سجل الأدلة",
        "none": "لا توصية واضحة — المقارنة لا تحسم",
        "pick": "اختيار المسؤول عن التوظيف",
        "footer": "وثيقة مساعدة للقرار: القرار للإنسان. أُنشئت بالذكاء الاصطناعي من أدلة السير الذاتية؛ تحقق منها قبل الاعتماد.",
        "meta": "النموذج {model} · نسخة التعليمات {version} · {at} · الثقة {confidence}",
        "candidate": "المرشح {n}",
        "unverified": "(لم يُعثر على الاقتباس في السيرة)",
        "page": "ص {page}",
        "not_stated": "غير مذكور",
        "tiers": {
            "strong": "مطابقة قوية",
            "potential": "مطابقة محتملة",
            "stretch": "مطابقة مع فجوة",
            "not_a_match": "غير مطابق",
        },  # fmt: skip
    },
    "en": {
        "title": "Decision memo",
        "job": "Job",
        "version": "version",
        "date": "Date",
        "candidates": "Candidates",
        "score": "Score",
        "tier": "Tier",
        "availability": "Availability",
        "salary": "Expected salary",
        "budget": "Budget",
        "recommendation": "Recommendation",
        "reasoning": "Reasoning",
        "risks": "Risks",
        "next": "Next steps",
        "evidence": "Evidence trail",
        "none": "No clear recommendation — the comparison does not settle it",
        "pick": "the hiring team's pick",
        "footer": "Decision support only: a person decides. Written by AI from CV evidence; verify before relying on it.",
        "meta": "Model {model} · prompt v{version} · {at} · confidence {confidence}",
        "candidate": "Candidate {n}",
        "unverified": "(quote not found in the CV)",
        "page": "p. {page}",
        "not_stated": "not stated",
        "tiers": {
            "strong": "Strong match",
            "potential": "Potential match",
            "stretch": "Stretch",
            "not_a_match": "Not a match",
        },  # fmt: skip
    },
}


def _texts(language: str) -> dict[str, Any]:
    return _TEXT["ar" if language == "ar" else "en"]


# --- the brief sent to the model -------------------------------------------------------------


def brief(view: dict[str, Any], pick_label: str | None) -> str:
    """Structured comparison, de-identified by construction: labels, scores, rationales."""
    job = view["job"]
    weights = {c["id"]: c for c in job["criteria"]}
    lines = [f"Job: {job['title']}", "Criteria:"]
    for c in job["criteria"]:
        tag = "MUST-HAVE" if c["must_have"] else "nice-to-have"
        lines.append(f"- {c['id']} | {tag} | weight {c['weight']} | {c['label']}")
    for i, c in enumerate(view["candidates"], start=1):
        r = c["result"]
        lines.append(f"\n=== #{i} ===")
        lines.append(
            f"Score {c['score']} / 100, tier {c['tier']}, model confidence {c['confidence']}"
        )
        for cid, s in r["criteria"].items():
            if cid not in weights:
                continue
            mark = "insufficient evidence" if s["insufficient_evidence"] else f"{s['score']}/4"
            if s.get("unsupported"):
                mark += " (no verified quote)"
            lines.append(f"- {cid}: {mark}. {s['rationale']}")
        if c["knockouts_failed"]:
            lines.append(
                "Misses must-have filters: " + ", ".join(k["label"] for k in c["knockouts_failed"])
            )
        risks = [r["code"] + (f" ({r['label']})" if r["label"] else "") for r in c["risks"]]
        if risks:
            lines.append("Risks found by code: " + "; ".join(risks))
        if r.get("trainable_gaps"):
            lines.append("Trainable gaps: " + ", ".join(r["trainable_gaps"]))
    label = {c["candidate_id"]: f"#{i}" for i, c in enumerate(view["candidates"], start=1)}
    for p in view["pairwise"]:
        res = p["result"]
        if p["status"] != "done" or not res:
            continue
        a, b = label.get(p["a_id"]), label.get(p["b_id"])
        if not a or not b:
            continue
        who = {"A": a, "B": b}.get(
            res["winner"], "no clear winner (the two orders disagreed or tied)"
        )
        lines.append(
            f"\nTie-breaker {a} vs {b}: {who}; separating criterion: {res['separator'] or 'none'}."
        )
    if pick_label:
        lines.append(f"\nThe hiring team is leaning towards {pick_label}.")
    return "\n".join(lines)


def _evidence(view: dict[str, Any], per_candidate: int = 3) -> list[dict[str, Any]]:
    """Verified quotes behind the heaviest criteria each candidate scores well on."""
    out = []
    crits = sorted(view["job"]["criteria"], key=lambda c: -c["weight"])
    for i, c in enumerate(view["candidates"], start=1):
        n = 0
        for crit in crits:
            s = c["result"]["criteria"].get(crit["id"])
            if not s or s["insufficient_evidence"] or s["score"] < 2:
                continue
            q = next((e for e in s["evidence"] if e["verified"]), None)
            if not q:
                continue
            out.append({"label": f"#{i}", "criterion": crit["label"], "score": s["score"],
                        "quote": q["quote"], "page": (q["span"] or {}).get("page")})  # fmt: skip
            n += 1
            if n >= per_candidate:
                break
    return out


def create(
    db: Database, llm, prompt, job_id: str, candidate_ids: list[str], *,
    recommended_id: str | None, language: str, use_cache: bool = True,
) -> str:  # fmt: skip
    view = compare.comparison(db, job_id, candidate_ids, blind=True)
    missing = [c["candidate_id"] for c in view["candidates"] if c["status"] != "done"]
    if missing:
        raise EvaluateFirst("Evaluate every candidate in the comparison first.")
    ids = [c["candidate_id"] for c in view["candidates"]]
    if recommended_id and recommended_id not in ids:
        raise compare.CompareError("The recommended candidate is not in the comparison.")
    pick_label = f"#{ids.index(recommended_id) + 1}" if recommended_id else None
    names = [
        r["name"] for r in db.query(
            "SELECT name FROM candidate_identity WHERE candidate_id IN (SELECT value FROM json_each(?))",
            (json.dumps(ids),),
        ) if r["name"]
    ]  # fmt: skip
    # Rationales were restored for display; tokenise any identifier that came back with them.
    data = Sanitizer().sanitize(brief(view, pick_label), {"name": names})
    res = llm.run(
        operation=PROMPT_NAME,
        prompt=prompt,
        data=data,
        output_model=MemoOutput,
        tier=ModelTier.DEEP,
        max_tokens=3000,
        system_suffix=f"Output language: {_LANGUAGE_NAME.get(language, 'English')}.",
        use_cache=use_cache,
    )
    out = res.value
    labels = {f"#{i}" for i in range(1, len(ids) + 1)}
    job = view["job"]
    memo = {
        "job": {"title": job["title"], "version": job["version"]},
        "budget": job["budget"],
        "candidates": [
            {
                "candidate_id": c["candidate_id"],
                "label": f"#{i}",
                "score": c["score"],
                "tier": c["tier"],
                "availability": c["availability"],
                "expected_salary": c["expected_salary"],
            }  # fmt: skip
            for i, c in enumerate(view["candidates"], start=1)
        ],
        "recommended": out.recommended if out.recommended in labels else None,
        "pick": pick_label,
        "headline": data.restore(out.headline),
        "reasoning": [data.restore(x) for x in out.reasoning[:6]],
        "risks": [data.restore(x) for x in out.risks[:6]],
        "next_steps": [data.restore(x) for x in out.next_steps[:5]],
        "evidence": _evidence(view),
        "confidence": round(max(0.0, min(1.0, out.confidence)), 2),
        "model": res.model,
        "prompt_version": res.prompt_version,
        "at": res.at,
    }
    memo_id = new_id()
    db.execute(
        "INSERT INTO decision_memos (id, job_id, job_version_id, candidate_ids_json,"
        " recommended_id, memo_json, language, ai_run_id) VALUES (?,?,?,?,?,?,?,?)",
        (memo_id, job_id, job["version_id"], json.dumps(ids), recommended_id,
         json.dumps(memo, ensure_ascii=False), language, res.run_id),
    )  # fmt: skip
    return memo_id


def get(db: Database, memo_id: str, *, blind: bool) -> dict[str, Any]:
    row = db.query_one("SELECT * FROM decision_memos WHERE id = ?", (memo_id,))
    if not row:
        raise store.JobNotFound("Memo not found.")
    memo = json.loads(row["memo_json"])
    t = _texts(row["language"])
    names = {}
    if not blind:
        names = {
            r["candidate_id"]: r["name"] for r in db.query(
                "SELECT candidate_id, name FROM candidate_identity"
                " WHERE candidate_id IN (SELECT value FROM json_each(?))",
                (row["candidate_ids_json"],),
            )
        }  # fmt: skip
    display = {}
    for i, c in enumerate(memo["candidates"], start=1):
        c["name"] = names.get(c["candidate_id"]) or t["candidate"].format(n=i)
        display[c["label"]] = c["name"]
    memo.update(
        id=row["id"], job_id=row["job_id"], language=row["language"], created_at=row["created_at"],
        ai_run_id=row["ai_run_id"], display=display,
    )  # fmt: skip
    return memo


def list_for_job(db: Database, job_id: str) -> list[dict[str, Any]]:
    return [
        {
            "id": r["id"],
            "created_at": r["created_at"],
            "language": r["language"],
            "candidate_ids": json.loads(r["candidate_ids_json"]),
        }  # fmt: skip
        for r in db.query(
            "SELECT id, created_at, language, candidate_ids_json FROM decision_memos"
            " WHERE job_id = ? ORDER BY created_at DESC",
            (job_id,),
        )
    ]


# --- rendering -------------------------------------------------------------------------------


def _swap(text: str, display: dict[str, str]) -> str:
    """Labels (#1..#5) in the model's text → the names (or blind labels) shown to people."""
    return re.sub(r"#([1-5])(?!\d)", lambda m: display.get(m.group(0), m.group(0)), text)


def sections(memo: dict[str, Any]) -> dict[str, Any]:
    """Language-specific content shared by the PDF and DOCX renderers."""
    t = _texts(memo["language"])
    d = memo["display"]
    rec = memo["recommended"]
    rec_line = d.get(rec, t["none"]) if rec else t["none"]
    if memo.get("pick"):
        rec_line += f" · {t['pick']}: {d.get(memo['pick'], memo['pick'])}"
    rows = [
        [
            c["name"],
            f"{c['score']:.0f}" if c["score"] is not None else "—",
            t["tiers"].get(c["tier"], c["tier"] or "—"),
            c["availability"] or t["not_stated"],
            c["expected_salary"] or t["not_stated"],
        ]  # fmt: skip
        for c in memo["candidates"]
    ]
    evidence = [
        f"{d.get(e['label'], e['label'])} — {e['criterion']} ({e['score']}/4): «{e['quote']}»"
        + (f" [{t['page'].format(page=e['page'])}]" if e.get("page") else "")
        for e in memo["evidence"]
    ]
    at = memo["at"][:16].replace("T", " ")
    return {
        "rtl": memo["language"] == "ar",
        "title": t["title"],
        "subtitle": f"{t['job']}: {memo['job']['title']} ({t['version']} {memo['job']['version']})"
        f" · {t['date']}: {memo['created_at'][:10]}",
        "head": [t["candidates"], t["score"], t["tier"], t["availability"], t["salary"]],
        "rows": rows,
        "budget": f"{t['budget']}: {memo['budget']}" if memo.get("budget") else "",
        "recommendation": (t["recommendation"], rec_line),
        "headline": _swap(memo["headline"], d),
        "lists": [
            (t["reasoning"], [_swap(x, d) for x in memo["reasoning"]]),
            (t["risks"], [_swap(x, d) for x in memo["risks"]]),
            (t["next"], [_swap(x, d) for x in memo["next_steps"]]),
            (t["evidence"], evidence),
        ],
        "meta": t["meta"].format(
            model=memo["model"],
            version=memo["prompt_version"],
            at=at,
            confidence=f"{memo['confidence']:.0%}",
        ),  # fmt: skip
        "footer": t["footer"],
    }


def _html(s: dict[str, Any], font_scale: float) -> str:
    """MuPDF's HTML engine lays out a paragraph by its `dir`; `text-align` there is logical
    (start/end), so it is left unset, and list bullets are text so they sit at the start."""
    e = html.escape
    d = "rtl" if s["rtl"] else "ltr"

    def size(pt: float) -> str:
        return f"{pt * font_scale:.1f}pt"

    cells = "".join(f"<th>{e(h)}</th>" for h in s["head"])
    body = "".join(
        "<tr>" + "".join(f"<td>{e(str(v))}</td>" for v in r) + "</tr>" for r in s["rows"]
    )
    parts = [
        f"<h1 dir='{d}'>{e(s['title'])}</h1>",
        f"<p dir='{d}' class='muted'>{e(s['subtitle'])}</p>",
        f"<table dir='{d}'><tr>{cells}</tr>{body}</table>",
    ]
    if s["budget"]:
        parts.append(f"<p dir='{d}' class='muted'>{e(s['budget'])}</p>")
    label, line = s["recommendation"]
    parts.append(f"<h2 dir='{d}'>{e(label)}: {e(line)}</h2><p dir='{d}'>{e(s['headline'])}</p>")
    for head, items in s["lists"]:
        if items:
            parts.append(f"<h3 dir='{d}'>{e(head)}</h3>")
            parts += [f"<p dir='{d}' class='li'>• {e(x)}</p>" for x in items]
    parts.append(f"<p dir='{d}' class='muted'>{e(s['meta'])}</p>")
    parts.append(f"<p dir='{d}' class='muted'>{e(s['footer'])}</p>")
    css = (
        "@font-face{font-family:tl;src:url(DejaVuSans.ttf)}"
        "@font-face{font-family:tl;src:url(DejaVuSans-Bold.ttf);font-weight:bold}"
        f"body{{font-family:tl;font-size:{size(10)};line-height:1.35}}"
        f"h1{{font-size:{size(17)};margin:0 0 2pt 0}} h2{{font-size:{size(12)};margin:8pt 0 2pt 0}}"
        f"h3{{font-size:{size(11)};margin:6pt 0 1pt 0}} p{{margin:2pt 0}} .li{{margin:0 8pt 1pt 8pt}}"
        f".muted{{color:#555;font-size:{size(8.5)}}}"
        "table{border-collapse:collapse;width:100%;margin:4pt 0}"
        f"th,td{{border:0.5pt solid #999;padding:2pt 4pt;font-size:{size(9)}}} th{{background:#eee}}"
    )
    return f"<html><head><style>{css}</style></head><body dir='{d}'>{''.join(parts)}</body></html>"


FONTS = Path(__file__).resolve().parent.parent / "assets" / "fonts"


def to_pdf(memo: dict[str, Any]) -> bytes:
    """One A4 page. Arabic is shaped and laid out right to left by the HTML renderer; text
    that would overflow is shrunk rather than cut."""
    import pymupdf

    s = sections(memo)
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    rect = pymupdf.Rect(42, 42, 553, 800)
    # A bundled font: the renderer's built-in Arabic fallback writes a wrong text layer for
    # lam (copy and paste and search would break), DejaVu Sans maps every glyph back.
    page.insert_htmlbox(rect, _html(s, 1.0), scale_low=0.5, archive=pymupdf.Archive(str(FONTS)))
    doc.subset_fonts()
    doc.set_metadata({"title": s["title"], "creator": "TalentLens"})
    data = doc.tobytes(garbage=3, deflate=True)
    doc.close()
    return data


def to_docx(memo: dict[str, Any]) -> bytes:
    from docx import Document
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from docx.shared import Pt

    s = sections(memo)
    doc = Document()

    def rtl(p) -> None:
        if not s["rtl"]:
            return
        p.alignment = WD_ALIGN_PARAGRAPH.RIGHT
        ppr = p._p.get_or_add_pPr()
        el = OxmlElement("w:bidi")
        el.set(qn("w:val"), "1")
        ppr.append(el)
        for run in p.runs:
            rpr = run._r.get_or_add_rPr()
            r = OxmlElement("w:rtl")
            r.set(qn("w:val"), "1")
            rpr.append(r)

    def para(text: str, style: str | None = None, small: bool = False):
        p = doc.add_paragraph(text, style=style)
        if small:
            for run in p.runs:
                run.font.size = Pt(8.5)
        rtl(p)
        return p

    rtl(doc.add_heading(s["title"], level=0))
    para(s["subtitle"], small=True)
    table = doc.add_table(rows=1, cols=len(s["head"]))
    table.style = "Table Grid"
    if s["rtl"]:
        tbl_pr = table._tbl.tblPr
        el = OxmlElement("w:bidiVisual")
        el.set(qn("w:val"), "1")
        tbl_pr.append(el)
    for cell, h in zip(table.rows[0].cells, s["head"], strict=True):
        cell.text = h
        rtl(cell.paragraphs[0])
    for row in s["rows"]:
        cells = table.add_row().cells
        for cell, v in zip(cells, row, strict=True):
            cell.text = str(v)
            rtl(cell.paragraphs[0])
    if s["budget"]:
        para(s["budget"], small=True)
    label, line = s["recommendation"]
    rtl(doc.add_heading(f"{label}: {line}", level=2))
    para(s["headline"])
    for head, items in s["lists"]:
        if not items:
            continue
        rtl(doc.add_heading(head, level=3))
        for x in items:
            para(x, style="List Bullet")
    para(s["meta"], small=True)
    para(s["footer"], small=True)
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()
