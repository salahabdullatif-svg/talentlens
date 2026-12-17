"""M4 evaluation: gap heatmap against the synthetic ground truth, insights latency at archive
scale, the tie-breaker's position-bias guard, and whether the exports open.

The AI parts (pairwise verdicts and memo text) need a real key: `make eval-ai`. Everything
here runs locally on synthetic data.
"""

from __future__ import annotations

import io
import json
import secrets
import shutil
import statistics
import subprocess
import tempfile
import time
import unicodedata
from datetime import date
from pathlib import Path
from typing import Any

from talentlens_engine.db.database import Database
from talentlens_engine.jobs import exports, insights, memo, store
from talentlens_engine.jobs.compare import PairCriterion, PairOutput, combine
from talentlens_engine.jobs.samples import SAMPLE_JOBS
from talentlens_engine.taxonomy import load_taxonomy

from .match_gold import truth_meets
from .search_corpus import generate, load

TODAY = date(2026, 12, 1)


def _ms(fn, repeat: int = 3) -> tuple[Any, float]:
    out, times = None, []
    for _ in range(repeat):
        t0 = time.perf_counter()
        out = fn()
        times.append((time.perf_counter() - t0) * 1000)
    return out, statistics.median(times)


def heatmap_and_latency(n: int) -> dict[str, Any]:
    tax = load_taxonomy()
    with tempfile.TemporaryDirectory() as tmp:
        db = Database(Path(tmp) / "decide.db", secrets.token_bytes(32))
        db.migrate()
        records = generate(n, seed=11)
        ids = load(db, records)
        truth = dict(zip(ids, (t for _, _, t in records), strict=True))
        # Half the CVs arrive before the trend window, half inside it.
        old = ids[: len(ids) // 2]
        db.execute(
            "UPDATE candidates SET created_at = '2025-01-01T00:00:00Z' WHERE id IN"
            " (SELECT value FROM json_each(?))",
            (json.dumps(old),),
        )
        jobs = [store.create_job(db, j, "sample")["id"] for j in SAMPLE_JOBS]
        cells = agree = level_agree = 0
        heat_ms = []
        for job_id, job in zip(jobs, SAMPLE_JOBS, strict=True):
            hm, ms = _ms(lambda job_id=job_id: insights.gap_heatmap(db, job_id))
            heat_ms.append(ms)
            for c, cell in zip(job.criteria, hm["cells"], strict=True):
                if not c.check:
                    continue
                expected = sum(truth_meets(c.check, t, tax) for t in truth.values())
                cells += 1
                agree += abs(cell["meet"] - expected) <= max(1, 0.02 * expected)
                level_agree += cell["level"] == insights.level(expected, insights.WELL_COVERED)
        _, overview_ms = _ms(lambda: insights.heatmap_overview(db))
        _, pool_ms = _ms(lambda: insights.pool_analytics(db))
        trend, trend_ms = _ms(lambda: insights.skills_trend(db, today=TODAY))
        rec_ms = [_ms(lambda j=j: insights.recommendations(db, j, blind=True))[1] for j in jobs]
        return {
            "n": n,
            "cells": cells,
            "count_agree": agree,
            "level_agree": level_agree,
            "heat_ms": max(heat_ms),
            "overview_ms": overview_ms,
            "pool_ms": pool_ms,
            "trend_ms": trend_ms,
            "rec_ms": max(rec_ms),
            "trend_sizes": (trend["recent"], trend["earlier"]),
        }


def position_bias_guard(pairs: int = 200) -> dict[str, int]:
    """A judge that always prefers whichever CV it reads first must never produce a winner;
    a judge that reads the evidence must keep its verdict when the order is swapped."""
    job = SAMPLE_JOBS[1]
    ids = [c.id for c in job.criteria]

    def out(pick: str) -> PairOutput:
        crits = [PairCriterion(criterion_id=i, better=pick, rationale="", evidence_a=[],
                               evidence_b=[]) for i in ids]  # fmt: skip
        return PairOutput(criteria=crits, overall=pick, summary="", confidence=0.7)

    same = lambda q: q  # noqa: E731
    biased_winner = consistent_kept = 0
    for k in range(pairs):
        biased = combine(job, out("A"), out("A"), same, same, str, str)
        biased_winner += biased["winner"] in ("A", "B")
        truth = "A" if k % 2 else "B"
        swapped = {"A": "B", "B": "A"}[truth]
        fair = combine(job, out(truth), out(swapped), same, same, str, str)
        consistent_kept += fair["winner"] == truth and fair["separator"] is not None
    return {"pairs": pairs, "biased_winner": biased_winner, "consistent_kept": consistent_kept}


def _sample_memo(language: str) -> dict[str, Any]:
    names = {"#1": "Rami Haddad", "#2": "لينا صعب", "#3": "المرشح 3"}
    return {
        "language": language, "display": names, "recommended": "#2", "pick": "#1",
        "job": {"title": "Data Engineer", "version": 2}, "budget": "3,000–3,500 USD",
        "candidates": [
            {"name": "Rami Haddad", "score": 78.5, "tier": "strong", "availability": "1 month",
             "expected_salary": "3,200 USD"},
            {"name": "لينا صعب", "score": 81.0, "tier": "strong", "availability": "", "expected_salary": ""},
            {"name": "المرشح 3", "score": 64.0, "tier": "potential", "availability": "",
             "expected_salary": "2,800 USD"},
        ],
        "headline": "#2 leads on data pipelines (Airflow, Spark) over the last 3 years.",
        "reasoning": ["#2 leads #1 on the heaviest criterion (30%).", "Both hold English C1."] * 3,
        "risks": ["#2 has no verified cloud quote."] * 3, "next_steps": ["Spark work sample for #2."] * 3,
        "evidence": [{"label": "#2", "criterion": "Data pipelines", "score": 4,
                      "quote": "Built Airflow pipelines processing 2TB/day", "page": 1}] * 6,
        "confidence": 0.72, "model": "test", "prompt_version": 1, "at": "2026-12-17T10:20:00Z",
        "created_at": "2026-12-17T10:21:00Z",
    }  # fmt: skip


def exports_check() -> dict[str, Any]:
    import pymupdf
    from docx import Document
    from openpyxl import load_workbook

    out: dict[str, Any] = {}
    for lang in ("ar", "en"):
        m = _sample_memo(lang)
        pdf, pdf_ms = _ms(lambda m=m: memo.to_pdf(m))
        docx, docx_ms = _ms(lambda m=m: memo.to_docx(m))
        doc = pymupdf.open(stream=pdf, filetype="pdf")
        text = unicodedata.normalize("NFKC", doc[0].get_text())
        title = "مذكرة قرار" if lang == "ar" else "Decision memo"
        d = Document(io.BytesIO(docx))
        out[lang] = {
            "pdf_pages": doc.page_count,
            "pdf_fonts_embedded": all(f[3] for f in doc[0].get_fonts())
            and bool(doc[0].get_fonts()),
            "pdf_title": title in text and "لينا صعب" in text,
            "pdf_no_labels": "#2" not in text,
            "pdf_ms": pdf_ms,
            "docx_rtl": ("w:bidi" in d.paragraphs[0]._p.xml) == (lang == "ar"),
            "docx_ms": docx_ms,
        }
    view = {
        "job": {"criteria": [{"id": "p", "label": "Data pipelines", "weight": 60, "must_have": True},
                             {"id": "s", "label": "SQL", "weight": 40, "must_have": False}]},
        "candidates": [{"name": "لينا صعب", "score": 81.0, "tier": "strong", "experience_months": 60,
                        "availability": "", "expected_salary": "", "strengths": [], "risks": [],
                        "result": {"criteria": {"p": {"score": 4, "insufficient_evidence": False,
                                                       "rationale": "قادت", "evidence": []}}}}],
    }  # fmt: skip
    xlsx = exports.comparison_xlsx(view, "ar")
    wb = load_workbook(io.BytesIO(xlsx))
    out["xlsx_rtl"] = all(ws.sheet_view.rightToLeft for ws in wb.worksheets)
    out["xlsx_numbers"] = isinstance(wb.worksheets[0].cell(2, 2).value, int | float)
    # Open each file in an office suite, when one is installed.
    soffice = shutil.which("soffice")
    out["office"] = None
    if soffice:
        with tempfile.TemporaryDirectory() as tmp:
            files = {"memo.docx": memo.to_docx(_sample_memo("ar")), "cmp.xlsx": xlsx}
            for name, data in files.items():
                (Path(tmp) / name).write_bytes(data)
            # The memo goes through PDF; the workbook is read back as cells (CSV), because
            # the office suite's own PDF text layer splits some Arabic words.
            for name, fmt in (("memo.docx", "pdf"), ("cmp.xlsx", "csv")):
                subprocess.run(
                    [soffice, "--headless", "--convert-to", fmt, "--outdir", tmp, name],
                    cwd=tmp, capture_output=True, timeout=180, check=False,
                )  # fmt: skip
            opened = {}
            memo_pdf = Path(tmp) / "memo.pdf"
            ok = memo_pdf.exists() and pymupdf.open(memo_pdf).page_count >= 1
            if ok:
                txt = unicodedata.normalize("NFKC", pymupdf.open(memo_pdf)[0].get_text())
                ok = "لينا صعب" in txt
            opened["memo.docx"] = ok
            csv_file = Path(tmp) / "cmp.csv"
            opened["cmp.xlsx"] = csv_file.exists() and "لينا صعب" in csv_file.read_text(
                encoding="utf-8", errors="replace"
            )
            out["office"] = opened
    return out


def run(n: int = 20_000) -> dict[str, Any]:
    return {
        "heat": heatmap_and_latency(n),
        "bias": position_bias_guard(),
        "exports": exports_check(),
    }


def report_section(res: dict[str, Any]) -> list[str]:
    h, b, e = res["heat"], res["bias"], res["exports"]

    def ok(x: bool) -> str:
        return "yes" if x else "**NO**"

    office = e["office"]
    office_line = (
        "not installed (skipped)"
        if office is None
        else ", ".join(f"{k}: {ok(v)}" for k, v in office.items())
    )
    return [
        "## Comparison, decision memo and insights (M4)",
        "",
        f"Synthetic archive of {h['n']:,} profiles; 5 sample jobs. All computed locally.",
        "",
        "### Gap heatmap against the ground truth",
        "",
        f"- Criteria with a structured check: {h['cells']}",
        f"- Count within 2% of the synthetic truth: {h['count_agree']}/{h['cells']}",
        f"- Coverage level (well covered / scarce / absent) equal to the truth's: "
        f"{h['level_agree']}/{h['cells']}",
        "",
        "### Latency (median of 3, slowest job)",
        "",
        "| Step | ms |",
        "|---|---:|",
        f"| Gap heatmap, one job | {h['heat_ms']:.0f} |",
        f"| Heatmap overview, 5 jobs | {h['overview_ms']:.0f} |",
        f"| Strategic options, one job | {h['rec_ms']:.0f} |",
        f"| Pool analytics | {h['pool_ms']:.0f} |",
        f"| Skills trend ({h['trend_sizes'][0]:,} recent / {h['trend_sizes'][1]:,} earlier CVs) "
        f"| {h['trend_ms']:.0f} |",
        f"| Decision memo PDF (ar / en) | {e['ar']['pdf_ms']:.0f} / {e['en']['pdf_ms']:.0f} |",
        f"| Decision memo DOCX (ar / en) | {e['ar']['docx_ms']:.0f} / {e['en']['docx_ms']:.0f} |",
        "",
        "### Tie-breaker position-bias guard",
        "",
        f"- A judge that always prefers the CV it reads first: winner reported in "
        f"{b['biased_winner']}/{b['pairs']} pairs (must be 0).",
        f"- A judge that follows the evidence: verdict and separating criterion kept in "
        f"{b['consistent_kept']}/{b['pairs']} pairs (must be all).",
        "",
        "### Exports",
        "",
        f"- PDF memo (Arabic): {e['ar']['pdf_pages']} page, fonts embedded "
        f"{ok(e['ar']['pdf_fonts_embedded'])}, Arabic text and names present "
        f"{ok(e['ar']['pdf_title'])}, labels replaced by names {ok(e['ar']['pdf_no_labels'])}",
        f"- PDF memo (English): {e['en']['pdf_pages']} page, fonts embedded "
        f"{ok(e['en']['pdf_fonts_embedded'])}, text present {ok(e['en']['pdf_title'])}",
        f"- DOCX right-to-left in Arabic only: {ok(e['ar']['docx_rtl'] and e['en']['docx_rtl'])}",
        f"- XLSX right-to-left sheets: {ok(e['xlsx_rtl'])}; numbers stored as numbers: "
        f"{ok(e['xlsx_numbers'])}",
        f"- Opened in LibreOffice and Arabic text read back: {office_line}",
        "",
        "Caveats: the heatmap is checked against the same synthetic generator the index was "
        "built from, so it measures counting, not extraction quality. The PDF text layer holds "
        "Arabic presentation forms (shaped glyphs); copy-paste from some readers yields those "
        "forms rather than base letters. Pairwise verdicts and memo wording need `make eval-ai`.",
        "",
    ]
