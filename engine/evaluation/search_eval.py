"""M2 search evaluation: the 20 gold natural-language queries and the latency benchmark.

Both run on fictional profiles from `search_corpus.py`, loaded into an encrypted temporary
database through the production indexing code.

- Gold queries: the local rule reader must produce the expected filters and ignore the
  protected words, and the search must return exactly the candidates whose ground truth
  satisfies the query's predicate.
- Benchmark: median and p95 latency of typical searches on `n` profiles (default 50,000).
  Semantic ranking needs stored vectors; the local model is optional and not installed in
  CI, so the benchmark stores unit-random 1024-dimension vectors (BGE-M3's size) and a
  random query vector. That measures the vector search exactly as in production but not
  the model's own time to embed the query (measured separately once installed), and says
  nothing about ranking quality. The report states this.
"""

from __future__ import annotations

import secrets
import statistics
import tempfile
import time
from pathlib import Path

import numpy as np

from talentlens_engine.db.database import Database
from talentlens_engine.search.engine import SearchContext, search
from talentlens_engine.search.nl import interpret_rules
from talentlens_engine.search.query import Filters, LanguageReq, SearchQuery
from talentlens_engine.search.vectors import VectorIndex

from .search_corpus import TODAY, generate, load
from .search_gold import QUERIES

TARGET_MS = 500
DIM = 1024


class _RandomQueryVector:
    """Benchmark-only: random unit query vectors of the production size."""

    name = "benchmark-random-1024"

    def __init__(self, seed: int = 2):
        self.rng = np.random.default_rng(seed)

    def embed(self, texts: list[str]) -> np.ndarray:
        v = self.rng.standard_normal((len(texts), DIM)).astype(np.float32)
        return v / np.linalg.norm(v, axis=1, keepdims=True)


def _all_ids(ctx: SearchContext, q: SearchQuery) -> set[str]:
    got: set[str] = set()
    off = 0
    while True:
        r = search(ctx, q.model_copy(update={"limit": 200, "offset": off}))
        got |= {i["id"] for i in r["items"]}
        off += 200
        if off >= r["total"]:
            return got


def gold(db: Database, truth: dict) -> list[dict]:
    ctx = SearchContext(db=db, today=TODAY)
    rows = []
    for g in QUERIES:
        interp = interpret_rules(g.text)
        f = interp.query.filters.model_dump()
        wrong = {k: (f.get(k), v) for k, v in g.expect.items() if f.get(k) != v}
        expected = {c for c, t in truth.items() if g.predicate(t)}
        got = _all_ids(ctx, interp.query)
        rows.append(
            {
                "id": g.id,
                "text": g.text,
                "filters_ok": not wrong,
                "wrong": wrong,
                "ignored_ok": len(interp.ignored) == g.ignored,
                "ignored": interp.ignored,
                "expected": len(expected),
                "missing": len(expected - got),
                "extra": len(got - expected),
                "passed": not wrong and got == expected and len(interp.ignored) == g.ignored,
            }
        )
    return rows


def _store_random_vectors(db: Database, model: str) -> None:
    rng = np.random.default_rng(1)
    rids = [r["rid"] for r in db.query("SELECT rid FROM candidate_facets")]
    with db.transaction() as conn:
        for i in range(0, len(rids), 2000):
            chunk = rids[i : i + 2000]
            v = rng.standard_normal((len(chunk), DIM)).astype(np.float32)
            v /= np.linalg.norm(v, axis=1, keepdims=True)
            conn.executemany(
                "INSERT OR REPLACE INTO candidate_vectors(rid, model, embedding) VALUES (?,?,?)",
                [(r, model, x.tobytes()) for r, x in zip(chunk, v, strict=True)],
            )


BENCH = {
    "keyword": SearchQuery(text="python"),
    "boolean": SearchQuery(text='(ifrs OR audit) AND "finance manager" -intern'),
    "filters": SearchQuery(
        filters=Filters(
            countries=["GCC"],
            min_years=5,
            languages=[LanguageReq(code="en", min_level=5)],
        )
    ),
    "nl_hybrid_filtered": SearchQuery(
        semantic="finance manager with IFRS reporting at a big four firm",
        filters=Filters(countries=["LB"], min_years=3),
    ),
    "nl_hybrid_broad": SearchQuery(semantic="data pipelines in the cloud for retail analytics"),
    "keyword_plus_meaning": SearchQuery(text="ifrs", semantic="finance manager big four"),
    "listing": SearchQuery(),
}


def benchmark(db: Database, repeats: int = 15) -> dict:
    model = _RandomQueryVector.name
    _store_random_vectors(db, model)
    vectors = VectorIndex(db)
    t0 = time.perf_counter()
    vectors.count(model)
    load_ms = (time.perf_counter() - t0) * 1000
    ctx = SearchContext(db=db, embedder=_RandomQueryVector(), vectors=vectors, today=TODAY)
    out = {}
    for name, q in BENCH.items():
        search(ctx, q)  # warm caches
        times, total = [], 0
        for _ in range(repeats):
            t = time.perf_counter()
            r = search(ctx, q)
            times.append((time.perf_counter() - t) * 1000)
            total = r["total"]
        times.sort()
        out[name] = {
            "median": statistics.median(times),
            "p95": times[int(0.95 * (len(times) - 1))],
            "max": times[-1],
            "total": total,
        }
    return {"queries": out, "vector_load_ms": load_ms}


def run(n: int = 50_000, gold_n: int = 3_000) -> dict:
    with tempfile.TemporaryDirectory() as tmp:
        db = Database(Path(tmp) / "gold.db", secrets.token_bytes(32))
        db.migrate()
        records = generate(gold_n)
        ids = load(db, records)
        truth = {cid: t for cid, (_, _, t) in zip(ids, records, strict=True)}
        gold_rows = gold(db, truth)
        db.close()

        db = Database(Path(tmp) / "bench.db", secrets.token_bytes(32))
        db.migrate()
        t0 = time.perf_counter()
        load(db, generate(n))
        load_s = time.perf_counter() - t0
        bench = benchmark(db)
        db.close()
    return {"gold": gold_rows, "gold_n": gold_n, "bench": bench, "n": n, "load_s": load_s}


def report_section(res: dict) -> list[str]:
    g = res["gold"]
    passed = sum(r["passed"] for r in g)
    ar = sum(r["passed"] for r in g if r["id"].startswith("ar"))
    en = sum(r["passed"] for r in g if r["id"].startswith("en"))
    q = res["bench"]["queries"]
    worst = max(v["p95"] for v in q.values())
    lines = [
        "## Search (M2)",
        "",
        "| Metric | Result | Target |",
        "|---|---|---|",
        f"| Gold natural-language queries | {passed}/{len(g)} (ar {ar}/10, en {en}/10) | 20/20 |",
        f"| Hybrid search p95 on {res['n']:,} profiles (worst query) | {worst:.0f} ms | < {TARGET_MS} ms |",
        "",
        f"### Gold queries ({res['gold_n']:,} fictional profiles; local rule reader, no AI)",
        "",
        "| Id | Query | Filters | Protected words ignored | Expected | Missing | Extra | Result |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for r in g:
        lines.append(
            f"| {r['id']} | {r['text']} | {'ok' if r['filters_ok'] else r['wrong']} | "
            f"{', '.join(r['ignored']) or '—'} | {r['expected']} | {r['missing']} | {r['extra']} | "
            f"{'PASS' if r['passed'] else 'FAIL'} |"
        )
    lines += [
        "",
        f"### Latency ({res['n']:,} fictional profiles, encrypted database)",
        "",
        f"Loading and indexing took {res['load_s']:.0f} s; loading the vector index on first "
        f"use took {res['bench']['vector_load_ms']:.0f} ms (once per unlock).",
        "",
        "| Query | Results | Median | p95 | Max |",
        "|---|---|---|---|---|",
    ]
    for name, v in q.items():
        lines.append(
            f"| {name} | {v['total']:,} | {v['median']:.1f} ms | {v['p95']:.1f} ms | {v['max']:.1f} ms |"
        )
    lines += [
        "",
        "Semantic ranking used stored unit-random 1024-dimension vectors and a random query "
        "vector: this times the production vector search (binary shortlist + exact cosine) "
        "but not the local model's query embedding, and measures nothing about ranking quality.",
        "",
    ]
    return lines
