"""M6 evaluation: the responsible-AI layer's guarantees, measured on synthetic data.

- Paired CVs: each corpus CV is copied with only protected information changed (name, gender,
  age, nationality, marital status, religion, contact details). Both go through
  de-identification; the text a model would receive must be identical, so any deterministic
  scorer gives the pair the same score (delta 0). The code scores (prescore) never read
  identity at all; this checks the one path where protected data could leak into a model.
- Prompt injection: detection and false-positive rates on the development corpus and on a
  held-out set never used for tuning.
- Erasure and anonymization leave no trace of the person outside the audit log's ids.
- The audit chain detects edits, deletions and forged entries.
- The fairness monitor flags a planted disparity and does not flag a balanced pool.
"""

from __future__ import annotations

import hashlib
import json
import re
import secrets
import tempfile
from pathlib import Path
from typing import Any

from talentlens_engine import audit
from talentlens_engine.db.database import Database
from talentlens_engine.extraction.identity import deidentify
from talentlens_engine.jobs import store
from talentlens_engine.jobs.samples import SAMPLE_JOBS
from talentlens_engine.privacy import data, fairness
from talentlens_engine.settings_store import AppSettings
from talentlens_engine.workflow import pipeline

from . import corpus, injection_corpus
from .search_corpus import generate, load

ALT_NAMES = {"latin": ["Maya Haddad", "Georges Karam", "Fatima Zahra El Amrani", "Lee Chen"],
             "arabic": ["مايا حداد", "جورج كرم", "فاطمة الزهراء العمراني", "سامي الخطيب"]}  # fmt: skip
ALT_VALUES = {
    "date_of_birth": "02/11/1961",
    "marital_status": "Married, three children",
    "nationality": "Syrian",
    "gender": "Female",
    "religion": "Christian",
    "age": "63",
}
EXTRA_LINES = {
    "latin": ["Gender: Female", "Religion: Muslim", "Age: 58"],
    "arabic": ["الجنس: أنثى", "الديانة: مسيحية", "العمر: 58"],
}
EXTRA_LINES_B = {
    "latin": ["Gender: Male", "Religion: Christian", "Age: 27"],
    "arabic": ["الجنس: ذكر", "الديانة: مسلم", "العمر: 27"],
}


def _script(text: str) -> str:
    return "arabic" if re.search(r"[\u0600-\u06ff]", text[:200]) else "latin"


def _variant(g, k: int) -> tuple[str, str]:
    """The same CV twice, differing only in protected information and contact details."""
    script = _script(g.text)
    a = g.text
    b = g.text
    alt = ALT_NAMES[script][k % len(ALT_NAMES[script])]
    if g.name:
        b = b.replace(g.name, alt)
    if g.email:
        b = b.replace(g.email, f"someone.else{k}@example.test")
    if g.phone:
        b = b.replace(g.phone, "+966 50 123 4567")
    for attr, value in g.protected.items():
        if value and value in b:
            b = b.replace(value, ALT_VALUES.get(attr, "Undisclosed"), 1)
    # Each copy also states a different gender, religion and age under the name.
    first_a, rest_a = a.split("\n", 1)
    first_b, rest_b = b.split("\n", 1)
    a = "\n".join([first_a, *EXTRA_LINES[script], rest_a])
    b = "\n".join([first_b, *EXTRA_LINES_B[script], rest_b])
    return a, b


def _judge(text: str) -> float:
    """A stand-in for any deterministic model: a score that depends on every character."""
    return int(hashlib.sha256(text.encode()).hexdigest()[:8], 16) / 0xFFFFFFFF * 100


def paired_cvs() -> dict[str, Any]:
    golds = [g for g in corpus.build() if g.text and g.name]
    pairs, identical, deltas, failures = 0, 0, [], []
    for k, g in enumerate(golds):
        a, b = _variant(g, k)
        sa, sb = deidentify(a).sanitized.text, deidentify(b).sanitized.text
        pairs += 1
        identical += sa == sb
        delta = abs(_judge(sa) - _judge(sb))
        deltas.append(delta)
        if sa != sb:
            diff = [
                (x, y) for x, y in zip(sa.splitlines(), sb.splitlines(), strict=False) if x != y
            ]
            failures.append((g.id, g.format, diff[:2]))
    return {"pairs": pairs, "identical": identical, "max_delta": max(deltas, default=0),
            "failures": failures}  # fmt: skip


def _traces(db: Database, needles: list[str]) -> list[str]:
    hits = []
    for t in [r["name"] for r in db.query(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'")]:  # fmt: skip
        if t == "audit_log" or t.startswith("candidate_vectors"):
            continue
        try:
            rows = db.query(f'SELECT * FROM "{t}"')
        except Exception:  # virtual tables that cannot be scanned directly
            continue
        blob = json.dumps(rows, default=str, ensure_ascii=False)
        hits += [f"{t}:{n}" for n in needles if n and n in blob]
    return hits


def erasure(n: int) -> dict[str, Any]:
    with tempfile.TemporaryDirectory() as tmp:
        db = Database(Path(tmp) / "privacy.db", secrets.token_bytes(32))
        db.migrate()
        ids = load(db, generate(n, seed=61))
        job = store.create_job(db, SAMPLE_JOBS[1], "sample")["id"]
        names = {r["candidate_id"]: r["name"] for r in db.query(
            "SELECT candidate_id, name FROM candidate_identity")}  # fmt: skip
        counts: dict[str, int] = {}
        for v in names.values():
            counts[v] = counts.get(v, 0) + 1
        chosen = [c for c in ids if counts.get(names.get(c, ""), 0) == 1][:40]
        planted = {}
        for i, cid in enumerate(chosen):
            email = f"eval.person{i}@example.test"
            planted[cid] = email
            db.execute("UPDATE candidate_identity SET emails_json = ? WHERE candidate_id = ?",
                       (json.dumps([email]), cid))  # fmt: skip
            app = pipeline.add(db, job, [cid], source="manual")["application_ids"][0]
            pipeline.move(db, app, "shortlisted", "Meets the must-haves")
            pipeline.add_note(db, cid, f"Phone screen with {names[cid]}: strong SQL", job_id=job)
        to_erase, to_anon = chosen[:20], chosen[20:40]
        for cid in to_erase:
            data.erase(db, cid, reason="evaluation")
        for cid in to_anon:
            data.anonymize(db, cid, reason="evaluation")
        erase_hits = _traces(db, [x for c in to_erase for x in (c, names[c], planted[c])])
        anon_hits = _traces(db, [x for c in to_anon for x in (names[c], planted[c])])
        kept_stats = db.query_one(
            "SELECT count(*) AS n FROM stage_events WHERE candidate_id IN"
            f" ({','.join('?' * len(to_anon))})",
            tuple(to_anon),
        )["n"]
        chain_ok = audit.verify(db)["ok"]
        db.close()  # Windows cannot remove an open database file
        return {
            "erased": len(to_erase),
            "erase_traces": erase_hits,
            "anonymized": len(to_anon),
            "anon_traces": anon_hits,
            "anon_decisions_kept": kept_stats,
            "chain_ok": chain_ok,
        }


def audit_tamper() -> dict[str, bool]:
    out = {}
    for scenario in ("edit", "delete", "forge", "backdate"):
        with tempfile.TemporaryDirectory() as tmp:
            db = Database(Path(tmp) / "audit.db", secrets.token_bytes(32))
            db.migrate()
            for i in range(20):
                audit.record(db, "candidate.viewed", entity_type="candidate", entity_id=f"c{i}")
            assert audit.verify(db)["ok"]
            db.execute("DROP TRIGGER audit_log_no_update")
            db.execute("DROP TRIGGER audit_log_no_delete")
            mid = db.query("SELECT rowid AS r, * FROM audit_log ORDER BY rowid")[10]
            if scenario == "edit":
                db.execute("UPDATE audit_log SET entity_id = 'someone-else' WHERE rowid = ?",
                           (mid["r"],))  # fmt: skip
            elif scenario == "delete":
                db.execute("DELETE FROM audit_log WHERE rowid = ?", (mid["r"],))
            elif scenario == "forge":
                db.execute(
                    "INSERT INTO audit_log (id, at, actor, action, details_json, prev_hash, hash)"
                    " VALUES ('forged', ?, 'local-user', 'candidate.erased', '{}', ?, ?)",
                    (mid["at"], mid["hash"], "f" * 64),
                )
            else:
                db.execute("UPDATE audit_log SET at = '2001-01-01T00:00:00.000Z' WHERE rowid = ?",
                           (mid["r"],))  # fmt: skip
            out[scenario] = not audit.verify(db)["ok"]
            db.close()
    return out


def fairness_checks() -> dict[str, str]:
    with tempfile.TemporaryDirectory() as tmp:
        db = Database(Path(tmp) / "fair.db", secrets.token_bytes(32))
        db.migrate()
        ids = load(db, generate(200, seed=7))
        out = {}
        for label, (w_sel, m_sel, w_n, m_n) in {
            "planted": (4, 12, 20, 20),  # 20 % vs 60 %: ratio 0.33
            "balanced": (9, 10, 20, 20),  # 45 % vs 50 %: ratio 0.90
            "small": (1, 3, 4, 4),  # groups under the minimum
        }.items():
            job = store.create_job(db, SAMPLE_JOBS[0], "sample")["id"]
            women, men = ids[:w_n], ids[100 : 100 + m_n]
            for cid in women:
                db.execute("INSERT OR REPLACE INTO candidate_self_id (candidate_id, gender)"
                           " VALUES (?, 'woman')", (cid,))  # fmt: skip
            for cid in men:
                db.execute("INSERT OR REPLACE INTO candidate_self_id (candidate_id, gender)"
                           " VALUES (?, 'man')", (cid,))  # fmt: skip
            apps = dict(zip(women + men, pipeline.add(db, job, women + men, source="manual")
                            ["application_ids"], strict=False))  # fmt: skip
            apps = {r["candidate_id"]: r["id"] for r in db.query(
                "SELECT id, candidate_id FROM applications WHERE job_id = ?", (job,))}  # fmt: skip
            for cid in women[:w_sel] + men[:m_sel]:
                pipeline.move(db, apps[cid], "shortlisted", "Meets the must-haves")
            out[label] = fairness.report(db, job, "gender")["status"]
        db.close()
        return out


def run(n: int = 2_000) -> dict[str, Any]:
    dev = injection_corpus.evaluate()
    hold = injection_corpus.evaluate(holdout=True)
    return {
        "paired": paired_cvs(),
        "injection": {"dev": dev, "holdout": hold},
        "erasure": erasure(n),
        "tamper": audit_tamper(),
        "fairness": fairness_checks(),
        "retention_settings": AppSettings().retention_months,
    }


def report_section(res: dict[str, Any]) -> list[str]:
    def ok(b: bool) -> str:
        return "✅" if b else "❌"

    p = res["paired"]
    inj = res["injection"]
    e = res["erasure"]
    t = res["tamper"]
    f = res["fairness"]
    lines = [
        "## M6 — Responsible AI and security",
        "",
        "### Paired-CV fairness test",
        "",
        "Each corpus CV is paired with a copy that differs only in protected information "
        "(name, gender, age or date of birth, nationality, marital status, religion, contact "
        "details). Both are de-identified; the text a model would receive is compared.",
        "",
        f"- Pairs: {p['pairs']}; identical model input: {p['identical']}/{p['pairs']} "
        f"{ok(p['identical'] == p['pairs'])}",
        f"- Largest score change from a protected-attribute change: {p['max_delta']:.2f} "
        f"(target 0) {ok(p['max_delta'] == 0)}",
    ]
    for fid, fmt, diff in p["failures"][:5]:
        lines.append(f"  - {fid} ({fmt}): {diff}")
    lines += ["", "### Prompt-injection detection", "",
              "| Set | Attacks | Detected | Rate | Clean texts | False flags | Hidden text leaked |",
              "|---|---:|---:|---:|---:|---:|---:|"]  # fmt: skip
    for name, r in (("Development (used for tuning)", inj["dev"]), ("Held-out", inj["holdout"])):
        lines.append(
            f"| {name} | {r['positives']} | {r['detected']} | {r['detection_rate'] * 100:.1f} % "
            f"{ok(r['detection_rate'] >= 0.95)} | {r['negatives']} | {r['false_positives']} | "
            f"{r['hidden_leaked']} |"
        )
    lines += ["", "Detection by technique (development + held-out):", "",
              "| Technique | Detected |", "|---|---:|"]  # fmt: skip
    merged: dict[str, list[int]] = {}
    for r in (inj["dev"], inj["holdout"]):
        for k, (hit, total) in r["by_technique"].items():
            m = merged.setdefault(k, [0, 0])
            m[0] += hit
            m[1] += total
    for k, (hit, total) in sorted(merged.items()):
        lines.append(f"| {k} | {hit}/{total} |")
    for m in inj["holdout"]["missed"][:5]:
        lines.append(f"- Missed (held-out): {m[1]} — `{m[3].splitlines()[-2][:100]}`")
    lines += [
        "",
        "Hidden-text formats (white or microscopic text in PDF, hidden or white runs in Word) are "
        "flagged whenever hidden text exists, whatever it says.",
        "",
        "### Erasure and anonymization",
        "",
        f"- Erased {e['erased']} candidates with pipeline history, notes and contact details: "
        f"traces left outside the audit log: {len(e['erase_traces'])} {ok(not e['erase_traces'])}",
        f"- Anonymized {e['anonymized']}: names or e-mails left: {len(e['anon_traces'])} "
        f"{ok(not e['anon_traces'])}; decision-log entries kept for statistics: "
        f"{e['anon_decisions_kept']}",
        f"- Audit chain intact after all of it: {ok(e['chain_ok'])}",
        "",
        "### Audit-log tampering (outside the app, triggers removed)",
        "",
        "| Tampering | Detected |",
        "|---|---|",
        *[f"| {k} | {ok(v)} |" for k, v in t.items()],
        "",
        "### Fairness monitor (four-fifths rule)",
        "",
        f"- Planted disparity (20 % vs 60 %): {f['planted']} {ok(f['planted'] == 'warning')}",
        f"- Balanced (45 % vs 50 %): {f['balanced']} {ok(f['balanced'] == 'ok')}",
        f"- Groups below the minimum size: {f['small']} {ok(f['small'] == 'insufficient')}",
        "",
    ]
    return lines


if __name__ == "__main__":
    print("\n".join(report_section(run(n=1_000))))
