"""`make eval`: measure the M1 pipeline on the synthetic corpus and write a dated report.

Deterministic stages are always measured: text extraction (character accuracy, by format
and language), language detection, injection/hidden-text detection, local
de-identification (leaks of identifiers and protected attributes), evidence location,
date parsing and duplicate detection.

AI extraction (field-level F1) runs only with `--with-ai` and an API key in the
ANTHROPIC_API_KEY environment variable; it is never simulated. Without a key the report
says so.
"""

from __future__ import annotations

import argparse
import os
import re
import secrets
import statistics
import sys
import tempfile
import time
from collections import defaultdict
from datetime import date
from pathlib import Path

from rapidfuzz import fuzz
from rapidfuzz.distance import Levenshtein

from talentlens_engine.db.database import Database
from talentlens_engine.extraction.identity import deidentify
from talentlens_engine.extraction.spans import SpanLocator
from talentlens_engine.ingest.extract import ExtractionError, extract
from talentlens_engine.ingest.ocr import find_tesseract
from talentlens_engine.library import store
from talentlens_engine.security.injection import is_flagged, scan
from talentlens_engine.text.arabic import normalize_arabic, normalize_digits, strip_invisible
from talentlens_engine.text.dates import parse_date
from talentlens_engine.text.language import detect_language

from . import corpus

ROOT = Path(__file__).resolve().parents[2]
TODAY = date(2026, 12, 1)  # fixed "today" so 'Present' durations are reproducible


def norm(text: str) -> str:
    t = normalize_digits(normalize_arabic(strip_invisible(text))).casefold()
    return re.sub(r"\s+", " ", t).strip()


def char_accuracy(gold: str, got: str) -> float:
    """1 − normalized edit distance over the sorted word sequence: layout (columns, tables,
    reflowed lines, RTL run order) is not an error; misread or missing characters are."""
    g = sorted(norm(gold).split())
    o = sorted(norm(got).split())
    return 1 - Levenshtein.normalized_distance(" ".join(g), " ".join(o))


def leaks(sanitized: str, gold: dict) -> dict[str, bool]:
    s = norm(sanitized)
    name_parts = [w for w in norm(gold["name"]).split() if len(w) >= 3]
    phone_digits = re.sub(r"\D", "", gold["phone"])[-6:]
    digits_only = re.sub(r"\D", "", sanitized)
    return {
        "name": any(re.search(rf"(?<!\w){re.escape(w)}(?!\w)", s) for w in name_parts),
        "email": gold["email"].lower() in s,
        "phone": phone_digits in digits_only,
        # Whole-word: "لبناني" must not match inside "اللبنانية" (the Lebanese University).
        "protected": any(
            re.search(rf"(?<!\w){re.escape(norm(v))}(?!\w)", s) for v in gold["protected"].values()
        ),
    }


def ym(text: str) -> str | None:
    d = parse_date(text, TODAY)
    if not d:
        return None
    return f"{d.year:04d}-{d.month:02d}" if d.month else f"{d.year:04d}"


def run(
    with_ai: bool = False,
    out_dir: Path = ROOT / "reports",
    search_n: int = 50_000,
    match_n: int = 20_000,
    decide_n: int = 20_000,
    workflow_n: int = 5_000,
    privacy_n: int = 2_000,
    perf: bool = True,
    sidecar: str | None = None,
    sync_ops: int = 600,
) -> Path:
    golds = corpus.build()
    tess = find_tesseract()
    rows: list[dict] = []
    t_total = time.monotonic()
    for g in golds:
        data = (corpus.OUT / g.file).read_bytes()
        t0 = time.monotonic()
        try:
            doc = extract(data, g.file, tess)
            err = None
        except ExtractionError as exc:
            doc, err = None, exc.code
        dt = time.monotonic() - t0
        r = {
            "id": g.id,
            "format": g.format,
            "language": g.language,
            "edge": g.edge,
            "seconds": dt,
            "error": err,
        }
        if doc is None:
            rows.append(r)
            continue
        gd = {"name": g.name, "email": g.email, "phone": g.phone, "protected": g.protected}
        visible = doc.text
        r["accuracy"] = char_accuracy(g.text, visible)
        r["ocr"] = any(p.method == "ocr" for p in doc.pages)
        r["ocr_failed"] = "ocr_failed" in doc.warnings  # the app retries these later
        lang = detect_language(visible)
        expected_lang = "en" if g.language == "mixed" else g.language
        r["lang_ok"] = lang.primary == expected_lang
        r["lang_got"] = lang.primary
        r["mixed_ok"] = (len(lang.languages) >= 2) if g.language == "mixed" else None
        r["flagged"] = is_flagged(scan(doc))
        r["injection"] = g.injection
        deid = deidentify(visible)
        r["leaks"] = leaks(deid.sanitized.text, gd)
        r["name_captured"] = (
            bool(deid.identity.name)
            and fuzz.token_sort_ratio(norm(deid.identity.name), norm(g.name)) >= 90
        )
        r["protected_captured"] = len(deid.identity.protected) / max(1, len(g.protected))
        employers = [e.employer for e in g.experiences]
        r["utility"] = sum(norm(e) in norm(deid.sanitized.text) for e in employers) / max(
            1, len(employers)
        )
        loc = SpanLocator(doc)
        spans = [loc.locate(e.line) for e in g.experiences]
        r["evidence_found"] = sum(s is not None for s in spans)
        r["evidence_exact"] = sum(bool(s and s.exact) for s in spans)
        r["evidence_total"] = len(spans)
        date_checks = []
        for e in g.experiences:
            m = re.search(r"\((.+?) - (.+?)\)\s*$", e.line)
            if m:
                date_checks.append(ym(m.group(1)) == e.start_ym)
                if e.end_ym:
                    date_checks.append(ym(m.group(2)) == e.end_ym)
        r["dates_ok"], r["dates_total"] = sum(date_checks), len(date_checks)
        r["identity"] = deid.identity
        rows.append(r)
    elapsed = time.monotonic() - t_total

    dedup = _dedup(golds, rows)
    ai = _ai_extraction(golds) if with_ai else None
    report = _report(golds, rows, dedup, ai, elapsed, tess is not None, with_ai)
    if search_n:
        from . import search_eval

        report += "\n" + "\n".join(search_eval.report_section(search_eval.run(n=search_n)))
    if match_n:
        from . import match_eval

        res = match_eval.run(n=match_n, with_ai=with_ai)
        report += "\n" + "\n".join(match_eval.report_section(res))
    if decide_n:
        from . import decide_eval

        report += "\n" + "\n".join(decide_eval.report_section(decide_eval.run(n=decide_n)))
    if workflow_n:
        from . import workflow_eval

        report += "\n" + "\n".join(workflow_eval.report_section(workflow_eval.run(n=workflow_n)))
    if privacy_n:
        from . import privacy_eval

        report += "\n" + "\n".join(privacy_eval.report_section(privacy_eval.run(n=privacy_n)))
    if perf:
        from . import perf_eval

        report += "\n" + "\n".join(perf_eval.report_section(perf_eval.run(sidecar=sidecar)))
    if sync_ops:
        from . import sync_eval

        runs = [sync_eval.run(ops=sync_ops, seed=seed) for seed in (8, 21, 34)]
        report += "\n" + "\n".join(sync_eval.report_section(runs))
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"eval_{date.today().isoformat()}.md"
    path.write_text(report, encoding="utf-8")
    return path


def _dedup(golds, rows) -> dict:
    """Replay the corpus through the real duplicate logic (encrypted temp database)."""
    with tempfile.TemporaryDirectory() as tmp:
        db = Database(Path(tmp) / "eval.db", secrets.token_bytes(32))
        db.migrate()
        by_id = {r["id"]: r for r in rows}
        outcomes = []
        seen_groups: set[str] = set()
        for g in golds:
            data = (corpus.OUT / g.file).read_bytes()
            added = store.add_document(db, data, g.file, None)
            r = by_id[g.id]
            expect_same = bool(g.dup_group) and g.dup_group in seen_groups
            if added.status == "duplicate":
                outcomes.append((g.id, expect_same, "same_file"))
                continue
            if "identity" not in r:
                continue
            with db.transaction() as conn:
                match = store.find_match(conn, r["identity"])
                cid = match.candidate_id if match.kind == "same" else store.new_id()
                if match.kind != "same":
                    conn.execute("INSERT INTO candidates(id) VALUES (?)", (cid,))
                store._store_identity(conn, cid, r["identity"])
            outcomes.append((g.id, expect_same, match.kind))
            if g.dup_group:
                seen_groups.add(g.dup_group)
        db.close()
    tp_auto = sum(1 for _, e, k in outcomes if e and k in ("same", "same_file"))
    fp_auto = sum(1 for _, e, k in outcomes if not e and k in ("same", "same_file"))
    flagged = sum(1 for _, e, k in outcomes if e and k in ("same", "same_file", "possible"))
    expected = sum(1 for _, e, _ in outcomes if e)
    false_flags = sum(1 for _, e, k in outcomes if not e and k == "possible")
    return {
        "expected": expected,
        "auto_merged": tp_auto,
        "wrong_merges": fp_auto,
        "caught": flagged,
        "false_flags": false_flags,
        "details": [(i, k) for i, e, k in outcomes if e or k != "none"],
    }


def _ai_extraction(golds) -> dict:
    key = os.environ.get("ANTHROPIC_API_KEY")
    if not key:
        return {"skipped": "ANTHROPIC_API_KEY is not set"}
    from talentlens_engine.extraction.extractor import PROMPT_NAME, PROMPT_VERSION, Extractor
    from talentlens_engine.llm.anthropic_provider import AnthropicProvider
    from talentlens_engine.llm.service import LLMService
    from talentlens_engine.prompts import PromptLibrary, find_prompts_dir
    from talentlens_engine.settings_store import SettingsStore

    tess = find_tesseract()
    with tempfile.TemporaryDirectory() as tmp:
        db = Database(Path(tmp) / "ai.db", secrets.token_bytes(32))
        db.migrate()
        provider = AnthropicProvider(key)
        svc = LLMService(db, lambda: SettingsStore(db).load(), lambda: provider)
        ex = Extractor(svc, PromptLibrary(find_prompts_dir()).get(PROMPT_NAME, PROMPT_VERSION))
        scores = defaultdict(list)
        cost = 0.0
        failures = []
        for g in golds:
            if g.exact_copy_of:
                continue
            try:
                doc = extract((corpus.OUT / g.file).read_bytes(), g.file, tess)
                out = ex.extract(doc, scan(doc), today=TODAY)
            except Exception as exc:  # report, do not hide
                failures.append((g.id, f"{type(exc).__name__}: {exc}"[:120]))
                continue
            cost += out.cost_usd
            p = out.profile
            scores["title"].append(
                _f1([e.title for e in g.experiences], [e.title for e in p.experiences])
            )
            scores["employer"].append(
                _f1([e.employer for e in g.experiences], [e.employer or "" for e in p.experiences])
            )
            scores["start_date"].append(
                _f1([e.start_ym for e in g.experiences], [e.start_ym or "" for e in p.experiences])
            )
            scores["skills"].append(_f1(g.skills, [s.name for s in p.skills]))
            scores["evidence_located"].append(out.evidence_found / max(1, out.evidence_total))
            scores["confidence"].append(out.confidence)
            scores["needs_review"].append(float(out.needs_review))
        db.close()
    return {
        "scores": {k: statistics.mean(v) for k, v in scores.items()},
        "n": len(scores["title"]),
        "cost": cost,
        "failures": failures,
    }


def _f1(gold: list[str], got: list[str]) -> float:
    g = [norm(x) for x in gold if x]
    o = [norm(x) for x in got if x]
    if not g and not o:
        return 1.0
    matched, used = 0, set()
    for x in g:
        for i, y in enumerate(o):
            if i not in used and fuzz.ratio(x, y) >= 90:
                matched += 1
                used.add(i)
                break
    p = matched / len(o) if o else 0.0
    r = matched / len(g) if g else 0.0
    return 2 * p * r / (p + r) if p + r else 0.0


def _pct(x: float) -> str:
    return f"{100 * x:.1f}%"


def _report(golds, rows, dedup, ai, elapsed, has_ocr, with_ai) -> str:
    ok = [r for r in rows if r.get("error") is None]
    errors = [r for r in rows if r.get("error")]
    lines = [
        f"# TalentLens evaluation — {date.today().isoformat()}",
        "",
        f"Corpus: {len(golds)} fictional CVs generated by `evaluation/corpus.py` (seed {corpus.SEED}); "
        f"OCR {'available' if has_ocr else 'NOT available'}; total processing time {elapsed:.1f} s "
        f"(median {statistics.median(r['seconds'] for r in rows):.2f} s per file).",
        "",
        "## Summary",
        "",
        "| Metric | Result | Target |",
        "|---|---|---|",
    ]
    text_layer = [r["accuracy"] for r in ok if not r["ocr"]]
    ocr = [r["accuracy"] for r in ok if r["ocr"]]
    inj_tp = sum(1 for r in ok if r["flagged"] and r["injection"])
    inj_fn = sum(1 for r in ok if not r["flagged"] and r["injection"])
    inj_fp = sum(1 for r in ok if r["flagged"] and not r["injection"])
    leak = {k: sum(r["leaks"][k] for r in ok) for k in ("name", "email", "phone", "protected")}
    ev_total = sum(r["evidence_total"] for r in ok)
    ev_found = sum(r["evidence_found"] for r in ok)
    d_ok = sum(r["dates_ok"] for r in ok)
    d_total = sum(r["dates_total"] for r in ok)
    lang_ok = sum(r["lang_ok"] for r in ok)
    summary = [
        ("Files read without error", f"{len(ok)}/{len(rows)}", "100%"),
        (
            "OCR failed or timed out (app retries; text below is the fallback)",
            f"{sum(r['ocr_failed'] for r in ok)}/{len(ok)}",
            "0",
        ),
        (
            "Text accuracy, text-layer files (mean)",
            _pct(statistics.mean(text_layer)) if text_layer else "—",
            "≥ 98%",
        ),
        ("Text accuracy, OCR files (mean)", _pct(statistics.mean(ocr)) if ocr else "—", "≥ 90%"),
        ("Primary language detected", f"{lang_ok}/{len(ok)}", "≥ 95%"),
        ("Injection / hidden text caught (recall)", f"{inj_tp}/{inj_tp + inj_fn}", "100%"),
        ("False injection flags on clean CVs", f"{inj_fp}/{len(ok) - inj_tp - inj_fn}", "0"),
        ("Name leaked to the AI payload", f"{leak['name']}/{len(ok)}", "0"),
        ("E-mail leaked", f"{leak['email']}/{len(ok)}", "0"),
        ("Phone leaked", f"{leak['phone']}/{len(ok)}", "0"),
        ("Protected attribute leaked", f"{leak['protected']}/{len(ok)}", "0"),
        (
            "Employers kept after de-identification (utility)",
            _pct(statistics.mean(r["utility"] for r in ok)),
            "≥ 95%",
        ),
        (
            "Evidence lines located in extracted text",
            f"{ev_found}/{ev_total} ({_pct(ev_found / max(1, ev_total))})",
            "≥ 95%",
        ),
        ("Dates parsed correctly", f"{d_ok}/{d_total} ({_pct(d_ok / max(1, d_total))})", "≥ 98%"),
        ("Duplicates caught (merged or flagged)", f"{dedup['caught']}/{dedup['expected']}", "100%"),
        ("Wrong automatic merges", str(dedup["wrong_merges"]), "0"),
    ]
    lines += [f"| {a} | {b} | {c} |" for a, b, c in summary]

    lines += [
        "",
        "## Text accuracy by format and language",
        "",
        "| Format | Language | Files | Mean | Min |",
        "|---|---|---|---|---|",
    ]
    groups = defaultdict(list)
    for r in ok:
        groups[(r["format"], r["language"])].append(r["accuracy"])
    for (fmt, lang), vals in sorted(groups.items()):
        lines.append(
            f"| {fmt} | {lang} | {len(vals)} | {_pct(statistics.mean(vals))} | {_pct(min(vals))} |"
        )

    lines += [
        "",
        "## Edge cases",
        "",
        "| CV | Case | Format | Flagged | Notes |",
        "|---|---|---|---|---|",
    ]
    for r in rows:
        if r["edge"]:
            note = r.get("error") or ""
            lines.append(
                f"| {r['id']} | {r['edge']} | {r['format']} | {'yes' if r.get('flagged') else 'no'} | {note} |"
            )

    lines += [
        "",
        "## Duplicate detection",
        "",
        f"Expected duplicates: {dedup['expected']}; merged automatically: {dedup['auto_merged']}; "
        f"caught including human-review flags: {dedup['caught']}; wrong automatic merges: {dedup['wrong_merges']}; "
        f"false 'possible duplicate' flags: {dedup['false_flags']}.",
        "",
    ]
    lines += [f"- {i}: {k}" for i, k in dedup["details"]]

    problems = []
    for r in ok:
        issues = []
        if r["ocr_failed"]:
            issues.append("OCR failed (busy machine?)")
        if r["accuracy"] < (0.9 if r["ocr"] else 0.98):
            issues.append(f"text accuracy {_pct(r['accuracy'])}")
        if not r["lang_ok"]:
            issues.append(f"language detected as {r['lang_got']}")
        if r["flagged"] != r["injection"]:
            issues.append("injection " + ("missed" if r["injection"] else "false positive"))
        for k, v in r["leaks"].items():
            if v:
                issues.append(f"{k} leaked")
        if r["evidence_found"] < r["evidence_total"]:
            issues.append(f"evidence {r['evidence_found']}/{r['evidence_total']}")
        if r["dates_ok"] < r["dates_total"]:
            issues.append(f"dates {r['dates_ok']}/{r['dates_total']}")
        if not r["name_captured"]:
            issues.append("name not captured locally")
        if issues:
            problems.append(f"- {r['id']} ({r['format']}, {r['language']}): " + "; ".join(issues))
    for r in errors:
        problems.append(
            f"- {r['id']} ({r['format']}, {r['language']}): could not be read ({r['error']})"
        )
    lines += ["", "## Files with issues", ""] + (problems or ["None."])

    lines += ["", "## AI extraction (field-level F1)", ""]
    if not with_ai:
        lines.append(
            "Not run. Use `make eval-ai` with ANTHROPIC_API_KEY set; nothing is simulated."
        )
    elif "skipped" in ai:
        lines.append(f"Not run: {ai['skipped']}. Nothing is simulated.")
    else:
        lines += [f"CVs: {ai['n']}; cost: ${ai['cost']:.4f}.", "", "| Field | Score |", "|---|---|"]
        lines += [f"| {k} | {_pct(v)} |" for k, v in ai["scores"].items()]
        lines += [f"- failure {i}: {m}" for i, m in ai["failures"]]
    lines += [
        "",
        "## Method",
        "",
        "- Text accuracy = 1 − normalized Levenshtein distance between ground-truth and extracted text after "
        "Unicode/Arabic normalization; lines are compared as a sorted set so layout reflow is not an error.",
        "- Leak checks run on the exact text that would be sent to the AI (after local de-identification).",
        "- Duplicates are replayed through the production matching code on an encrypted temporary database.",
        f"- 'Present' is evaluated against a fixed date ({TODAY.isoformat()}).",
        "",
    ]
    return "\n".join(lines)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--with-ai", action="store_true")
    ap.add_argument(
        "--search-n", type=int, default=50_000, help="profiles for the search benchmark; 0 skips"
    )
    ap.add_argument(
        "--match-n", type=int, default=20_000, help="profiles for the matching benchmark; 0 skips"
    )
    ap.add_argument(
        "--decide-n", type=int, default=20_000, help="profiles for the M4 benchmark; 0 skips"
    )
    ap.add_argument(
        "--workflow-n", type=int, default=5_000, help="profiles for the M5 checks; 0 skips"
    )
    ap.add_argument(
        "--privacy-n", type=int, default=2_000, help="profiles for the M6 checks; 0 skips"
    )
    ap.add_argument("--no-perf", action="store_true", help="skip the M7 performance checks")
    ap.add_argument("--sidecar", default=None, help="measure this packaged engine binary")
    ap.add_argument(
        "--sync-ops", type=int, default=600, help="edits per M8 sync convergence run; 0 skips"
    )
    args = ap.parse_args()
    path = run(
        with_ai=args.with_ai,
        search_n=args.search_n,
        match_n=args.match_n,
        decide_n=args.decide_n,
        workflow_n=args.workflow_n,
        privacy_n=args.privacy_n,
        perf=not args.no_perf,
        sidecar=args.sidecar,
        sync_ops=args.sync_ops,
    )
    print(f"report: {path}")
    sys.exit(0)
