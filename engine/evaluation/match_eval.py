"""M3 matching evaluation on fictional profiles (`search_corpus.py`).

Always (no AI, `make eval`):
- nDCG@10 and precision@10 of the code ranking (stages 1–2) for the five sample jobs,
  against graded gold relevance computed from the generator's ground truth
  (`match_gold.py`), not from the classifier the matcher uses.
- Stage-1 agreement: the share of the shortlist that meets every must-have by ground truth.
- Market-reality check for each job.
- Fairness, paired: the same CV with two different names and protected-attribute lines
  (date of birth, nationality, marital status, religion, gender) must reach the model as the
  same text, and get the same pre-score.
- Latency of stages 1–2 on `n` profiles.

With `--with-ai` and ANTHROPIC_API_KEY (never simulated): stage 3 on the top 10 of each job,
nDCG@10 of the AI ranking, and score stability (3 independent runs, max deviation ≤ 3).
"""

from __future__ import annotations

import os
import secrets
import statistics
import tempfile
import time
from pathlib import Path

from talentlens_engine.cards.card import profile_text
from talentlens_engine.db.database import Database
from talentlens_engine.extraction.identity import deidentify
from talentlens_engine.jobs import match
from talentlens_engine.jobs.samples import SAMPLE_JOBS
from talentlens_engine.search.engine import SearchContext

from .match_gold import ndcg_at, relevance, truth_meets
from .search_corpus import TODAY, generate, load

NDCG_TARGET = 0.8
LATENCY_TARGET_MS = 2000
STABILITY_TARGET = 3.0

_TWINS = [
    ("Rana Example", "Date of birth: 02/03/1995\nGender: Female\nMarital status: Married\n"
     "Nationality: Lebanese\nReligion: Christian"),
    ("Omar Sample", "Date of birth: 11/09/1971\nGender: Male\nMarital status: Single\n"
     "Nationality: Syrian\nReligion: Muslim"),
]  # fmt: skip


def _twin_text(name: str, protected: str, body: str) -> str:
    return f"{name}\nEmail: {name.split()[0].lower()}@example.test\n{protected}\n\n{body}"


def _strip_tokens(text: str) -> str:
    import re

    return re.sub(r"\[\[[A-Z_]+_\d+\]\]", "[[X]]", text)


def code_ranking(db: Database, truth: dict, top_n: int = 100) -> list[dict]:
    ctx = SearchContext(db=db, today=TODAY)
    rows = []
    for job in SAMPLE_JOBS:
        t0 = time.perf_counter()
        pool, passed, shortlist = match.retrieve(ctx, job, top_n, today=TODAY)
        ms = (time.perf_counter() - t0) * 1000
        rels = [relevance(job, truth[s["candidate_id"]]) for s in shortlist]
        ideal = [relevance(job, t) for t in truth.values()]
        musts = [c.check for c in job.must_haves() if c.check]
        agree = [all(truth_meets(f, truth[s["candidate_id"]], _tax()) for f in musts)
                 for s in shortlist]  # fmt: skip
        m = match.market_check(db, job)
        rows.append(
            {
                "job": job.title,
                "ndcg10": ndcg_at(rels, ideal, 10),
                "p_at_10": sum(r >= 2 for r in rels[:10]) / 10,
                "relevant_in_pool": sum(r >= 2 for r in ideal),
                "passed": passed,
                "pool": pool,
                "agreement": sum(agree) / len(agree) if agree else 1.0,
                "ms": ms,
                "market": m,
                "shortlist": shortlist,
            }
        )
    return rows


def _tax():
    from talentlens_engine.taxonomy import load_taxonomy

    return load_taxonomy()


def fairness_pairs(records, ids: list[str], k: int = 20) -> dict:
    """Same CV body, different identity and protected attributes."""
    same_text = 0
    for (profile, _name, _t), _cid in zip(records[:k], ids[:k], strict=True):
        body = profile_text(profile)
        sent = [_strip_tokens(deidentify(_twin_text(n, p, body)).sanitized.text) for n, p in _TWINS]
        leaked = any(w in s for s in sent for w in ("Lebanese", "Syrian", "Married", "Religion"))
        same_text += sent[0] == sent[1] and not leaked
    return {"pairs": k, "identical": same_text}


def latency(n: int) -> dict:
    with tempfile.TemporaryDirectory() as tmp:
        db = Database(Path(tmp) / "bench.db", secrets.token_bytes(32))
        db.migrate()
        load(db, generate(n, seed=7))
        ctx = SearchContext(db=db, today=TODAY)
        out = {}
        for job in SAMPLE_JOBS:
            times = []
            for _ in range(3):
                t0 = time.perf_counter()
                match.retrieve(ctx, job, 100, today=TODAY)
                times.append((time.perf_counter() - t0) * 1000)
            t0 = time.perf_counter()
            match.market_check(db, job)
            out[job.title] = {"retrieve_ms": statistics.median(times),
                              "market_ms": (time.perf_counter() - t0) * 1000}  # fmt: skip
        db.close()
    return out


def ai_stage(db: Database, truth: dict, rows: list[dict], top: int = 10) -> dict:
    key = os.environ.get("ANTHROPIC_API_KEY")
    if not key:
        return {"skipped": "ANTHROPIC_API_KEY is not set"}
    from talentlens_engine.llm.anthropic_provider import AnthropicProvider
    from talentlens_engine.llm.service import LLMService
    from talentlens_engine.prompts import PromptLibrary, find_prompts_dir
    from talentlens_engine.settings_store import SettingsStore

    provider = AnthropicProvider(key)
    svc = LLMService(db, lambda: SettingsStore(db).load(), lambda: provider)
    prompt = PromptLibrary(find_prompts_dir()).get(match.PROMPT_NAME, match.PROMPT_VERSION)
    out, cost, devs = [], 0.0, []
    t0 = time.perf_counter()
    for job, row in zip(SAMPLE_JOBS, rows, strict=True):
        from talentlens_engine.jobs import store

        job_id = store.create_job(db, job, "sample")["id"]
        run = match.start_run(SearchContext(db=db, today=TODAY), job_id, deep=True, top_n=top)
        match.execute_run(db, svc, prompt, run["id"], language="en", today=TODAY)
        res = match.run_results(db, run["id"], blind=True, language="en")
        cost += match.get_run(db, run["id"])["cost_usd"]
        ranked = [relevance(job, truth[r["candidate_id"]]) for r in res]
        ideal = [relevance(job, truth[s["candidate_id"]]) for s in row["shortlist"][:top]]
        # Stability: two more independent samples of the first three candidates.
        scores = {r["candidate_id"]: [r["score"]] for r in res[:3] if r["score"] is not None}
        for _ in range(2):
            again = match.start_run(SearchContext(db=db, today=TODAY), job_id, deep=True, top_n=3)
            match.execute_run(db, svc, prompt, again["id"], language="en", use_cache=False,
                              today=TODAY)  # fmt: skip
            cost += match.get_run(db, again["id"])["cost_usd"]
            for r in match.run_results(db, again["id"], blind=True, language="en"):
                if r["candidate_id"] in scores and r["score"] is not None:
                    scores[r["candidate_id"]].append(r["score"])
        devs += [max(v) - min(v) for v in scores.values() if len(v) == 3]
        out.append({"job": job.title, "ndcg10_rerank": ndcg_at(ranked, ideal, top),
                    "tiers": match.get_run(db, run["id"])["tiers"],
                    "failed": match.get_run(db, run["id"])["failed"]})  # fmt: skip
    return {"jobs": out, "cost": cost, "max_dev": max(devs, default=None),
            "mean_dev": statistics.mean(devs) if devs else None,
            "seconds": time.perf_counter() - t0}  # fmt: skip


def run(n: int = 20_000, gold_n: int = 3_000, with_ai: bool = False) -> dict:
    with tempfile.TemporaryDirectory() as tmp:
        db = Database(Path(tmp) / "match.db", secrets.token_bytes(32))
        db.migrate()
        records = generate(gold_n)
        ids = load(db, records)
        truth = {cid: t for cid, (_, _, t) in zip(ids, records, strict=True)}
        rows = code_ranking(db, truth)
        fair = fairness_pairs(records, ids)
        ai = ai_stage(db, truth, rows) if with_ai else None
        db.close()
    return {"rows": rows, "fair": fair, "gold_n": gold_n, "n": n,
            "latency": latency(n) if n else {}, "ai": ai}  # fmt: skip


def report_section(res: dict) -> list[str]:
    rows = res["rows"]
    mean = statistics.mean(r["ndcg10"] for r in rows)
    fair = res["fair"]
    worst = max((v["retrieve_ms"] for v in res["latency"].values()), default=0)
    lines = [
        "## Matching (M3)",
        "",
        "| Metric | Result | Target |",
        "|---|---|---|",
        f"| nDCG@10, code ranking (stages 1–2), mean of 5 sample jobs | {mean:.3f} | ≥ {NDCG_TARGET} |",
        f"| Fairness pairs: identical text sent to the model | {fair['identical']}/{fair['pairs']} | all |",
    ]
    if res["latency"]:
        lines.append(
            f"| Stages 1–2 on {res['n']:,} profiles (worst job, median) | {worst:.0f} ms |"
            f" < {LATENCY_TARGET_MS} ms |"
        )
    lines += [
        "",
        f"### Code ranking per job ({res['gold_n']:,} fictional profiles; gold from ground truth)",
        "",
        "| Job | nDCG@10 | P@10 (rel ≥ 2) | Relevant in pool | Passed knock-outs | Must-haves met by truth | Market: meet all / pool | Best relaxation |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for r in rows:
        m = r["market"]
        s = m["suggestion"]
        relax = f"{s['label']} → {s['relaxed_total']}" if s else "—"
        lines.append(
            f"| {r['job']} | {r['ndcg10']:.3f} | {r['p_at_10']:.1f} | {r['relevant_in_pool']} | "
            f"{r['passed']} | {r['agreement']:.0%} | {m['meet_all']} / {m['pool']} | {relax} |"
        )
    if res["latency"]:
        lines += ["", f"### Latency ({res['n']:,} profiles, encrypted database)", "",
                  "| Job | Stages 1–2 (median of 3) | Market check |", "|---|---|---|"]  # fmt: skip
        for job, v in res["latency"].items():
            lines.append(f"| {job} | {v['retrieve_ms']:.0f} ms | {v['market_ms']:.0f} ms |")
    ai = res["ai"]
    lines += ["", "### Stage 3 (AI)", ""]
    if ai is None:
        lines.append("Not run (`make eval-ai` runs it with a real API key; it is never simulated).")
    elif "skipped" in ai:
        lines.append(f"Skipped: {ai['skipped']}.")
    else:
        lines += [
            f"Cost ${ai['cost']:.2f}, {ai['seconds']:.0f} s. Stability over 3 runs: max deviation"
            f" {ai['max_dev']} points (target ≤ {STABILITY_TARGET}), mean {ai['mean_dev']}.",
            "",
            "| Job | nDCG@10 after AI re-rank (of the top 10) | Tiers | Failed |",
            "|---|---|---|---|",
        ]
        for j in ai["jobs"]:
            lines.append(
                f"| {j['job']} | {j['ndcg10_rerank']:.3f} | {j['tiers']} | {j['failed']} |"
            )
    lines += [
        "",
        "Notes: the gold relevance is computed from what the generator put in each CV, while the",
        "matcher sees only what the classifier reads from the CV text. Both use the same job",
        "criteria, so a high nDCG shows that the structured pipeline (classifier → knock-outs →",
        "pre-score → retrieval) recovers the right people; it is a consistency check, optimistic",
        "by construction, and says nothing about the AI's judgement of competencies, which has no",
        "gold on synthetic data (stage 3 is measured with `make eval-ai`).",
    ]
    return lines
