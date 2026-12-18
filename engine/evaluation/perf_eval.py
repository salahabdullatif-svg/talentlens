"""M7 performance checks against the Section 9 targets.

Measured here, on the machine that runs `make eval`:

- engine cold start: process start to "ready" line and to the first answered /health, and
  memory after setup and a short idle (embedding model not loaded, as the target says).
  With `--sidecar PATH` the packaged engine binary is measured instead of `python -m`;
- local import work for a two-page text PDF: text extraction, injection scan,
  de-identification and evidence location (everything except the cloud AI call);
- deep ranking of 100 candidates: the real orchestration (stage 1–2 retrieval, parallel
  stage 3, scoring, verification, storage) with a stand-in provider that sleeps a fixed
  time per call instead of calling Claude. This is labelled in the report; it measures our
  overhead and parallelism, and the report projects the total for real call latencies.

Search over 50,000 profiles is measured by the M2 section (search_eval).
"""

from __future__ import annotations

import json
import math
import os
import re
import secrets
import statistics
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from pathlib import Path

from talentlens_engine.extraction.identity import deidentify
from talentlens_engine.extraction.spans import SpanLocator
from talentlens_engine.ingest.extract import extract
from talentlens_engine.jobs import match
from talentlens_engine.jobs.samples import SAMPLE_JOBS
from talentlens_engine.llm.provider import LLMProvider, ProviderCall, RawCompletion, Usage
from talentlens_engine.security.injection import scan

from .search_corpus import generate, load

TARGETS = {"cold_start_s": 3.0, "idle_mb": 400, "import_s": 15.0, "rank100_s": 180.0}


# --- process memory (the engine and any child it started) -----------------------------------


def _tree_rss_kb(root: int) -> int:
    if sys.platform == "win32":
        ps = ("Get-CimInstance Win32_Process | ForEach-Object "
              "{ \"$($_.ProcessId),$($_.ParentProcessId),$([int]($_.WorkingSetSize/1024))\" }")  # fmt: skip
        out = subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True,
                             text=True, check=True).stdout  # fmt: skip
    else:
        out = subprocess.run(["ps", "-A", "-o", "pid=,ppid=,rss="], capture_output=True,
                             text=True, check=True).stdout.replace(" ", ",")  # fmt: skip
    rows = []
    for line in out.splitlines():
        parts = [p for p in re.split(r"[,\s]+", line.strip()) if p]
        if len(parts) == 3 and all(p.isdigit() for p in parts):
            rows.append(tuple(int(p) for p in parts))
    keep, total, changed = {root}, 0, True
    while changed:
        changed = False
        for pid, ppid, _ in rows:
            if ppid in keep and pid not in keep:
                keep.add(pid)
                changed = True
    for pid, _, rss in rows:
        if pid in keep:
            total += rss
    return total


def _get(url: str, token: str) -> int:
    req = urllib.request.Request(url, headers={"Authorization": f"Bearer {token}"})
    with urllib.request.urlopen(req, timeout=5) as r:
        return r.status


def _post(url: str, token: str, body: dict) -> int:
    req = urllib.request.Request(url, data=json.dumps(body).encode(), method="POST", headers={
        "Authorization": f"Bearer {token}", "Content-Type": "application/json"})  # fmt: skip
    with urllib.request.urlopen(req, timeout=60) as r:
        return r.status


def startup(sidecar: str | None = None, idle_s: float = 3.0) -> dict:
    cmd = [sidecar] if sidecar else [sys.executable, "-m", "talentlens_engine"]
    with tempfile.TemporaryDirectory() as tmp:
        token = secrets.token_urlsafe(32)
        hs = {"token": token, "data_dir": str(Path(tmp) / "data"), "keyring": "memory"}
        t0 = time.perf_counter()
        proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                stderr=subprocess.DEVNULL, text=True)  # fmt: skip
        try:
            assert proc.stdin and proc.stdout
            proc.stdin.write(json.dumps(hs) + "\n")
            proc.stdin.flush()
            ready = json.loads(proc.stdout.readline())
            t_ready = time.perf_counter() - t0
            base = f"http://127.0.0.1:{ready['port']}"
            while True:
                try:
                    if _get(base + "/health", token) == 200:
                        break
                except OSError:
                    time.sleep(0.02)
            t_health = time.perf_counter() - t0
            locked_kb = _tree_rss_kb(proc.pid)
            _post(base + "/vault/setup", token, {"password": "perf-check-2026!", "remember": False})
            time.sleep(idle_s)
            idle_kb = _tree_rss_kb(proc.pid)
        finally:
            if proc.stdin:
                proc.stdin.close()  # the engine exits when stdin closes
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()
    return {"command": "sidecar binary" if sidecar else "python -m talentlens_engine",
            "ready_s": t_ready, "health_s": t_health, "locked_mb": locked_kb / 1024,
            "idle_mb": idle_kb / 1024}  # fmt: skip


# --- local import work for a two-page PDF -------------------------------------------------------

_PARAS = [
    "Senior Accountant with eight years in audit and financial reporting under IFRS.",
    "Led the monthly close for a regional distributor; prepared consolidated statements.",
    "Coordinated external audits with a Big Four firm and cut audit findings by half.",
    "Skills: IFRS, SAP FI, Excel modelling, budgeting, tax filings, team leadership.",
    "Languages: Arabic (native), English (C1), French (B2).",
    "Education: Bachelor of Business Administration, Accounting, 2014.",
]


def two_page_pdf(path: Path) -> None:
    import pymupdf

    doc = pymupdf.open()
    for page_no in range(2):
        page = doc.new_page()
        y = 72
        page.insert_text(
            (72, y), f"Lina Example - Curriculum Vitae (page {page_no + 1})", fontsize=14
        )
        for k in range(26):
            y += 26
            page.insert_text((72, y), _PARAS[(k + page_no) % len(_PARAS)], fontsize=10)
    doc.save(path)


def import_local(runs: int = 5) -> dict:
    with tempfile.TemporaryDirectory() as tmp:
        pdf = Path(tmp) / "cv.pdf"
        two_page_pdf(pdf)
        data = pdf.read_bytes()
        times = []
        for _ in range(runs):
            t0 = time.perf_counter()
            doc = extract(data, "cv.pdf")
            scan(doc)
            sanitized = deidentify(doc.text).sanitized.text
            loc = SpanLocator(doc)
            for line in _PARAS:
                loc.locate(line)
            times.append(time.perf_counter() - t0)
        chars = len(sanitized)
    return {"median_s": statistics.median(times), "max_s": max(times), "chars": chars}


# --- deep ranking orchestration -----------------------------------------------------------------


class SleepingScorer(LLMProvider):
    """Stand-in for the cloud model in this benchmark only: waits `latency` seconds and
    returns a valid answer quoting the CV. Never used by the application."""

    name = "benchmark"

    def __init__(self, latency: float):
        self.latency = latency
        self.calls = 0
        self.lock = threading.Lock()

    def complete_json(self, call: ProviderCall) -> RawCompletion:
        time.sleep(self.latency)
        with self.lock:
            self.calls += 1
        ids = re.findall(r"^- id: ([a-z0-9_]+) \|", call.system, flags=re.M)
        lines = [ln.strip() for ln in call.data_block.splitlines() if len(ln.strip()) > 12] or ["-"]
        out = {
            "criteria": [{"id": c, "score": 3, "insufficient_evidence": False,
                          "rationale": "Evidence in the CV.", "evidence": [lines[i % len(lines)]]}
                         for i, c in enumerate(ids)],
            "transferable_skills": [], "trainable_gaps": [], "recommendation": "Review.",
            "confidence": 0.7, "notes": [],
        }  # fmt: skip
        return RawCompletion(json.dumps(out), call.model, Usage(1500, 600), "end_turn")


def ranking(n_profiles: int = 3_000, top_n: int = 100, latency: float = 0.25) -> dict:
    from talentlens_engine.config import Handshake
    from talentlens_engine.security import secrets as sk
    from talentlens_engine.security.secrets import MemorySecretStore
    from talentlens_engine.state import EngineState

    with tempfile.TemporaryDirectory() as tmp:
        hs = Handshake(token=secrets.token_urlsafe(32), data_dir=Path(tmp), keyring="memory")
        state = EngineState(hs, secret_store=MemorySecretStore())
        state.autostart_workers = False
        state.setup("perf-check-2026!", remember=False)
        try:
            load(state.db, generate(n_profiles, seed=11))
            provider = SleepingScorer(latency)
            state.secrets.set(sk.ANTHROPIC_API_KEY, "benchmark-not-a-key")
            state.provider_factory = lambda: provider
            from talentlens_engine.jobs import rescore, store

            job = store.create_job(state.db, SAMPLE_JOBS[0], origin="sample")
            t0 = time.perf_counter()
            run_id = rescore.launch(state, job["id"], deep=True, top_n=top_n)
            total = time.perf_counter() - t0
            run = match.get_run(state.db, run_id)
        finally:
            state.lock()
    waves = math.ceil(provider.calls / match.WORKERS) if provider.calls else 0
    overhead = max(0.0, total - waves * latency)
    budget = TARGETS["rank100_s"]
    return {"candidates": provider.calls, "status": run["status"], "workers": match.WORKERS,
            "latency": latency, "total_s": total, "overhead_s": overhead, "waves": waves,
            "max_call_s": (budget - overhead) / waves if waves else None,
            "projection": {lat: waves * lat + overhead for lat in (5, 10, 15)},
            }  # fmt: skip


def run(sidecar: str | None = None) -> dict:
    return {"startup": startup(sidecar), "import": import_local(), "ranking": ranking()}


def report_section(res: dict) -> list[str]:
    s, i, r = res["startup"], res["import"], res["ranking"]
    ok = lambda b: "✅" if b else "❌"  # noqa: E731
    lines = [
        "## M7 — Performance (Section 9)",
        "",
        "| Check | Measured | Target | |",
        "|---|---|---|---|",
        f"| Engine start → ready ({s['command']}) | {s['ready_s']:.2f} s | < 3 s cold start | {ok(s['health_s'] < TARGETS['cold_start_s'])} |",
        f"| Engine start → first /health answer | {s['health_s']:.2f} s | < 3 s | {ok(s['health_s'] < TARGETS['cold_start_s'])} |",
        f"| Memory: locked / unlocked and idle (no embedding model) | {s['locked_mb']:.0f} / {s['idle_mb']:.0f} MB | < 400 MB | {ok(s['idle_mb'] < TARGETS['idle_mb'])} |",
        f"| Two-page PDF, local work (extract, scan, de-identify, locate) | {i['median_s'] * 1000:.0f} ms (max {i['max_s'] * 1000:.0f} ms) | part of < 15 s | {ok(i['max_s'] < 2)} |",
        f"| Deep ranking of {r['candidates']} candidates, orchestration overhead | {r['overhead_s']:.1f} s | — | |",
        f"| Deep ranking: longest AI call that still meets < 3 min ({r['workers']} parallel, {r['waves']} waves) | {r['max_call_s']:.1f} s | — | |",
        "",
        "Notes:",
        "",
        "- Memory is the engine process and its children. The desktop shell (WebView) is not "
        "included; measure it on the packaged app (see ADMIN_GUIDE.md).",
        f"- The ranking benchmark uses a stand-in provider that waits {r['latency']} s per call "
        "instead of calling Claude (labelled `benchmark`, never part of the app). It measures "
        "retrieval, parallelism, scoring, evidence checks and storage. Projected totals: "
        + ", ".join(f"{lat} s per call → {t:.0f} s" for lat, t in r["projection"].items())
        + ". Results stream: the first appears after one call.",
        "- The import target includes one fast-model extraction call, which is not made here; "
        "local work is a small part of the 15 s budget.",
    ]
    return lines


if __name__ == "__main__":
    out = run(sys.argv[1] if len(sys.argv) > 1 else None)
    print("\n".join(report_section(out)))
    os._exit(0)
