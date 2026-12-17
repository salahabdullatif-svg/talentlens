"""Excel exports (shortlist, comparison, gap heatmap, pool analytics). Arabic workbooks are laid
out right to left; numbers stay numbers so they can be sorted and charted in Excel."""

from __future__ import annotations

import io
from collections.abc import Iterable, Sequence
from typing import Any

from .memo import _texts

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"

_HEAD = {
    "ar": {
        "rank": "الترتيب", "name": "الاسم", "headline": "العنوان المهني", "role": "الدور",
        "years": "سنوات الخبرة", "score": "النتيجة", "tier": "الفئة", "prescore": "النتيجة الأولية",
        "gem": "جوهرة مخفية", "confidence": "الثقة", "status": "الحالة", "gaps": "الفجوات",
        "criterion": "المعيار", "weight": "الوزن", "must": "أساسي", "yes": "نعم", "no": "لا",
        "rationale": "التعليل", "evidence": "الدليل", "strengths": "نقاط القوة", "risks": "المخاطر",
        "availability": "التوفر", "salary": "الراتب المتوقع", "shortlist": "القائمة المختصرة",
        "compare": "المقارنة", "details": "التفاصيل", "insufficient": "أدلة غير كافية",
    },
    "en": {
        "rank": "Rank", "name": "Name", "headline": "Headline", "role": "Role",
        "years": "Years of experience", "score": "Score", "tier": "Tier", "prescore": "Pre-score",
        "gem": "Hidden gem", "confidence": "Confidence", "status": "Status", "gaps": "Gaps",
        "criterion": "Criterion", "weight": "Weight", "must": "Must-have", "yes": "Yes", "no": "No",
        "rationale": "Rationale", "evidence": "Evidence", "strengths": "Strengths", "risks": "Risks",
        "availability": "Availability", "salary": "Expected salary", "shortlist": "Shortlist",
        "compare": "Comparison", "details": "Details", "insufficient": "insufficient evidence",
    },
}  # fmt: skip


_RISK = {
    "ar": {"knockout": "لا يستوفي شرطاً إلزامياً", "weak_must_have": "معيار أساسي ضعيف",
           "unverified_must_have": "معيار أساسي غير موثق", "unsupported_score": "نتيجة بلا اقتباس موثق",
           "flag": "تنبيه اتساق"},
    "en": {"knockout": "misses a knock-out", "weak_must_have": "weak must-have",
           "unverified_must_have": "unverified must-have", "unsupported_score": "score without a verified quote",
           "flag": "consistency flag"},
}  # fmt: skip


def risk_text(risk: dict[str, Any], language: str) -> str:
    names = _RISK["ar" if language == "ar" else "en"]
    code = "flag" if risk["code"].startswith("flag_") else risk["code"]
    what = names.get(code, risk["code"])
    return f"{what}: {risk['label']}" if risk["label"] else what


def heads(language: str) -> dict[str, str]:
    return _HEAD["ar" if language == "ar" else "en"]


def workbook(
    sheets: Iterable[tuple[str, Sequence[str], Iterable[Sequence[Any]]]], *, rtl: bool
) -> bytes:
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill

    wb = Workbook()
    wb.remove(wb.active)
    bold, fill = Font(bold=True), PatternFill("solid", fgColor="EEEEEE")
    for title, head, rows in sheets:
        ws = wb.create_sheet(title[:31])
        ws.sheet_view.rightToLeft = rtl
        ws.append(list(head))
        for cell in ws[1]:
            cell.font, cell.fill = bold, fill
        widths = [len(str(h)) for h in head]
        for row in rows:
            ws.append(list(row))
            for i, v in enumerate(row):
                widths[i] = max(widths[i], min(60, len(str(v)) if v is not None else 0))
        for i, w in enumerate(widths):
            ws.column_dimensions[ws.cell(row=1, column=i + 1).column_letter].width = max(8, w + 2)
        wrap = Alignment(wrap_text=True, vertical="top")
        for row in ws.iter_rows(min_row=2):
            for cell in row:
                if isinstance(cell.value, str) and len(cell.value) > 40:
                    cell.alignment = wrap
        ws.freeze_panes = "A2"
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _years(months: int | None) -> float | None:
    return round(months / 12, 1) if months is not None else None


def shortlist_xlsx(items: list[dict[str, Any]], language: str) -> bytes:
    h, tiers = heads(language), _texts(language)["tiers"]
    rows = []
    for i, it in enumerate(items, start=1):
        r = it["result"] or {}
        rows.append([
            i, it["name"] or "", it["headline"] or "", it["role"] or "",
            _years(it["experience_months"]), it["score"], tiers.get(it["tier"] or "", ""),
            it["prescore"], h["yes"] if it["hidden_gem"] else "", it["confidence"], it["status"],
            ", ".join(r.get("gaps", [])),
        ])  # fmt: skip
    head = [h[k] for k in ("rank", "name", "headline", "role", "years", "score", "tier",
                           "prescore", "gem", "confidence", "status", "gaps")]  # fmt: skip
    return workbook([(h["shortlist"], head, rows)], rtl=language == "ar")


def comparison_xlsx(view: dict[str, Any], language: str) -> bytes:
    h, tiers = heads(language), _texts(language)["tiers"]
    t = _texts(language)
    people = view["candidates"]
    names = [p["name"] or t["candidate"].format(n=i) for i, p in enumerate(people, start=1)]
    summary = [
        [h["score"], *[p["score"] for p in people]],
        [h["tier"], *[tiers.get(p["tier"] or "", "") for p in people]],
        [h["years"], *[_years(p["experience_months"]) for p in people]],
        [h["availability"], *[p["availability"] or "" for p in people]],
        [h["salary"], *[p["expected_salary"] or "" for p in people]],
    ]
    for c in view["job"]["criteria"]:
        row = [f"{c['label']} ({c['weight']}%)"]
        for p in people:
            s = (p["result"] or {}).get("criteria", {}).get(c["id"])
            row.append(None if not s or s["insufficient_evidence"] else s["score"])
        summary.append(row)
    summary.append(
        [h["strengths"], *["; ".join(x["label"] for x in p["strengths"]) for p in people]]
    )
    summary.append(
        [h["risks"], *["; ".join(risk_text(x, language) for x in p["risks"]) for p in people]]
    )
    details = []
    for name, p in zip(names, people, strict=True):
        for c in view["job"]["criteria"]:
            s = (p["result"] or {}).get("criteria", {}).get(c["id"])
            if not s:
                continue
            quotes = " | ".join(e["quote"] for e in s["evidence"] if e["verified"])
            details.append([
                name, c["label"], c["weight"], h["yes"] if c["must_have"] else h["no"],
                h["insufficient"] if s["insufficient_evidence"] else s["score"],
                s["rationale"], quotes,
            ])  # fmt: skip
    detail_head = [h[k] for k in ("name", "criterion", "weight", "must", "score", "rationale",
                                  "evidence")]  # fmt: skip
    return workbook(
        [(h["compare"], [h["criterion"], *names], summary), (h["details"], detail_head, details)],
        rtl=language == "ar",
    )


_INSIGHT_HEAD = {
    "ar": {"heatmap": "خريطة الفجوات", "pool": "تحليل المخزون", "trend": "اتجاه المهارات",
           "job": "الوظيفة", "criterion": "المعيار", "weight": "الوزن", "source": "المصدر",
           "meet": "يستوفون", "of": "من أصل", "share": "النسبة", "level": "التغطية",
           "section": "القسم", "item": "البند", "count": "العدد", "skill": "المهارة",
           "recent": "حصة السير الحديثة", "earlier": "حصة السير الأقدم", "change": "التغير",
           "jobs": "وظائف تطلبها", "evaluated": "قُيّموا", "good": "مطابقات جيدة"},
    "en": {"heatmap": "Gap heatmap", "pool": "Pool analytics", "trend": "Skills trend",
           "job": "Job", "criterion": "Criterion", "weight": "Weight", "source": "Source",
           "meet": "Meet it", "of": "Out of", "share": "Share", "level": "Coverage",
           "section": "Section", "item": "Item", "count": "Count", "skill": "Skill",
           "recent": "Share of recent CVs", "earlier": "Share of earlier CVs", "change": "Change",
           "jobs": "Open jobs asking", "evaluated": "Evaluated", "good": "Good matches"},
}  # fmt: skip
_LEVEL = {
    "ar": {"well_covered": "مغطى جيداً", "scarce": "نادر", "absent": "غير موجود", "unknown": "غير معروف",
           "index": "الفهرس", "ai": "تقييم الذكاء الاصطناعي", "none": "—"},
    "en": {"well_covered": "Well covered", "scarce": "Scarce", "absent": "Absent", "unknown": "Unknown",
           "index": "Index", "ai": "AI evaluation", "none": "—"},
}  # fmt: skip


def insights_xlsx(
    overview: list[dict[str, Any]], pool: dict[str, Any], trend: dict[str, Any], language: str
) -> bytes:
    key = "ar" if language == "ar" else "en"
    h, lv = _INSIGHT_HEAD[key], _LEVEL[key]
    heat = [
        [
            j["title"],
            c["label"],
            c["weight"],
            lv[c["source"]],
            c["meet"],
            c["of"],
            c["share"],
            lv[c["level"]],
        ]  # fmt: skip
        for j in overview
        for c in j["cells"]
    ]
    rows: list[list[Any]] = []
    for section in ("skills", "languages", "geography"):
        rows += [[section, x["label"] or "—", x["count"], None, None] for x in pool[section]]
    rows += [[
        "experience", f"{b['from']}–{b['to']}" if b["to"] is not None else f"{b['from']}+",
        b["count"], None, None] for b in pool["experience"]]  # fmt: skip
    rows += [["seniority", x["id"], x["count"], None, None] for x in pool["seniority"]]
    rows += [["education", x["id"], x["count"], None, None] for x in pool["education"]]
    rows += [["sources", x["channel"], x["count"], x["evaluated"], x["good_matches"]]
             for x in pool["sources"]]  # fmt: skip
    trend_rows = [
        [r["label"], r["recent_share"], r["earlier_share"], r["change"], r["jobs"]]
        for r in trend["radar"] + [x for x in trend["emerging"] if x not in trend["radar"]]
    ]
    return workbook(
        [
            (
                h["heatmap"],
                [
                    h[k]
                    for k in (
                        "job",
                        "criterion",
                        "weight",
                        "source",
                        "meet",
                        "of",
                        "share",
                        "level",
                    )
                ],
                heat,
            ),  # fmt: skip
            (h["pool"], [h[k] for k in ("section", "item", "count", "evaluated", "good")], rows),
            (
                h["trend"],
                [h[k] for k in ("skill", "recent", "earlier", "change", "jobs")],
                trend_rows,
            ),  # fmt: skip
        ],
        rtl=key == "ar",
    )
