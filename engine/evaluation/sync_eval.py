"""M8 evaluation: do several computers stay consistent under concurrent edits?

Three engines share one sync folder. A seeded random script makes hundreds of edits on
all of them at once, through the real API: notes added, edited and deleted, tags created
with colliding names, candidates tagged and untagged, the same candidates added to the
same job's pipeline on two machines, pipeline moves, pools, reminders, job status changes
and candidate erasures. Machines sync at random moments in between, so edits cross in
flight. Afterwards every machine syncs until nothing is left, and the evaluation compares
every synchronised table row by row, checks that no row points to a missing parent, that
unique keys are unique and that every machine's audit chains verify. A fourth computer then
joins from the folder and must match too. All data is synthetic.
"""

from __future__ import annotations

import random
import tempfile
import time
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from talentlens_engine.api.app import create_app, new_session_token
from talentlens_engine.config import Handshake
from talentlens_engine.jobs.samples import SAMPLE_JOBS
from talentlens_engine.security import vault as vault_mod
from talentlens_engine.security.secrets import MemorySecretStore
from talentlens_engine.state import EngineState
from talentlens_engine.sync.tables import INSERT_ONLY, LOCAL_COLUMNS, all_info

from .search_corpus import generate, load

PASSWORD = "sync-eval-pass-42"
TAG_NAMES = ["Urgent", "Arabic", "Remote", "Senior", "Callback"]
STAGES = ["screened", "shortlisted", "interview", "offer", "rejected", "on_hold"]


class _Machine:
    def __init__(self, base: Path, name: str):
        hs = Handshake(token=new_session_token(), data_dir=base / name, keyring="memory")
        self.state = EngineState(hs, secret_store=MemorySecretStore())
        self.state.autostart_workers = False
        self.client = TestClient(create_app(self.state))
        self.client.headers["Authorization"] = f"Bearer {hs.token}"
        self.name = name

    def sync(self) -> dict:
        return self.state.sync.run_once()


def _settle(fleet: list[_Machine]) -> int:
    """Everybody syncs until a full pass moves nothing; returns the passes."""
    for passes in range(1, 11):
        moved = 0
        for m in fleet:
            res = m.sync()
            moved += res["sent"] + res["received"]
        if moved == 0:
            return passes
    return 10


def _dump(m: _Machine) -> dict[str, Any]:
    db = m.state.db
    with db.transaction() as conn:
        infos = all_info(conn)
    out: dict[str, Any] = {}
    for t, info in infos.items():
        cols = [c for c in info.columns if c not in LOCAL_COLUMNS.get(t, ())]
        rows = db.query(f"SELECT {', '.join(cols)} FROM {t} ORDER BY {', '.join(info.pk)}")
        if t in INSERT_ONLY:
            out[t] = sorted(r["id"] for r in rows)
        else:
            out[t] = [tuple(r.values()) for r in rows]
    return out


def _integrity(m: _Machine) -> dict[str, Any]:
    db = m.state.db
    with db.transaction() as conn:
        infos = all_info(conn)
    orphans = 0
    for t, info in infos.items():
        for col, parent in info.fks.items():
            if parent not in infos or len(infos[parent].pk) != 1:
                continue
            pcol = infos[parent].pk[0]
            orphans += db.query_one(
                f"SELECT count(*) AS n FROM {t} c WHERE c.{col} IS NOT NULL AND NOT EXISTS"
                f" (SELECT 1 FROM {parent} p WHERE p.{pcol} = c.{col})"
            )["n"]
    dup = 0
    for t, info in infos.items():
        for cols in info.uniques:
            key = ", ".join(cols)
            dup += db.query_one(
                f"SELECT count(*) AS n FROM (SELECT {key} FROM {t} GROUP BY {key}"
                f" HAVING count(*) > 1)"
            )["n"]
    audit = m.client.get("/audit/verify").json()
    return {"orphans": orphans, "duplicates": dup, "audit_ok": audit["ok"],
            "chains": audit.get("chains", 0)}  # fmt: skip


def _op(rng: random.Random, m: _Machine, jobs: list[str]) -> str:
    c, db = m.client, m.state.db
    cands = [r["id"] for r in db.query("SELECT id FROM candidates WHERE deleted_at IS NULL")]
    if not cands:
        return "none"
    cid = rng.choice(cands)
    kind = rng.choices(
        ["note", "edit_note", "del_note", "tag", "tag_add", "tag_remove", "pipeline", "move",
         "pool", "reminder", "job_status", "erase"],
        weights=[14, 10, 5, 4, 10, 5, 10, 12, 4, 6, 3, 1],
    )[0]  # fmt: skip
    if kind == "note":
        c.post(f"/candidates/{cid}/notes", json={"body": f"note {rng.random():.6f} by {m.name}"})
    elif kind in ("edit_note", "del_note"):
        notes = [r["id"] for r in db.query("SELECT id FROM notes")]
        if not notes:
            return "none"
        nid = rng.choice(notes)
        if kind == "edit_note":
            c.put(f"/notes/{nid}", json={"body": f"edited {rng.random():.6f} on {m.name}"})
        else:
            c.delete(f"/notes/{nid}")
    elif kind == "tag":
        c.post("/tags", json={"name": rng.choice(TAG_NAMES)})
    elif kind in ("tag_add", "tag_remove"):
        tags = [r["id"] for r in db.query("SELECT id FROM tags")]
        if not tags:
            return "none"
        path = "candidates" if kind == "tag_add" else "candidates/remove"
        c.post(f"/tags/{rng.choice(tags)}/{path}", json={"candidate_ids": [cid]})
    elif kind == "pipeline":
        # A small set of candidates, so two machines often add the same one to a job.
        c.post(
            f"/jobs/{rng.choice(jobs)}/pipeline", json={"candidate_ids": [rng.choice(cands[:12])]}
        )
    elif kind == "move":
        apps = [r["id"] for r in db.query("SELECT id FROM applications")]
        if not apps:
            return "none"
        c.post(f"/applications/{rng.choice(apps)}/move",
               json={"stage": rng.choice(STAGES), "reason": f"eval move on {m.name}"})  # fmt: skip
    elif kind == "pool":
        pools = [r["id"] for r in db.query("SELECT id FROM pools")]
        if not pools or rng.random() < 0.3:
            c.post("/pools", json={"name": f"Pool {rng.randint(1, 3)}"})
        else:
            c.post(f"/pools/{rng.choice(pools)}/candidates", json={"candidate_ids": [cid]})
    elif kind == "reminder":
        c.post(f"/candidates/{cid}/reminders",
               json={"due_at": "2027-01-15", "text": f"follow up ({m.name})"})  # fmt: skip
    elif kind == "job_status":
        c.post(f"/jobs/{rng.choice(jobs)}/status", json={"status": rng.choice(["open", "closed"])})
    elif kind == "erase":
        c.delete(f"/candidates/{cid}")
    return kind


def _hold_back(rng: random.Random, folder: Path, me: _Machine) -> list[tuple[Path, Path]]:
    mine = me.state.sync.status()["device"]
    held = []
    for f in (folder / "changes").rglob("*.tlsync"):
        if f.parent.name != mine and rng.random() < 0.3:
            hidden = f.with_name(f".held-{f.name}")
            f.rename(hidden)
            held.append((hidden, f))
    return held


def run(ops: int = 600, machines: int = 3, seed: int = 8, candidates: int = 60,
        lag: bool = True) -> dict[str, Any]:  # fmt: skip
    rng = random.Random(seed)
    # Cheap key derivation for the throwaway accounts (production parameters elsewhere).
    original = vault_mod.KdfParams
    vault_mod.KdfParams = _fast_kdf(original)
    tmp = tempfile.TemporaryDirectory(prefix="tl-sync-eval-")
    base = Path(tmp.name)
    fleet: list[_Machine] = []
    try:
        folder = base / "shared"
        first = _Machine(base, "m1")
        first.client.post("/vault/setup", json={"password": PASSWORD})
        load(first.state.db, generate(candidates, seed=seed))
        jobs = [
            first.client.post("/jobs", json={"profile": SAMPLE_JOBS[i].model_dump()}).json()["id"]
            for i in range(1, 4)
        ]
        first.client.post("/sync/enable", json={"folder": str(folder)})
        fleet.append(first)
        t0 = time.perf_counter()
        for i in range(2, machines + 1):
            m = _Machine(base, f"m{i}")
            r = m.client.post("/sync/join", json={"folder": str(folder), "password": PASSWORD})
            assert r.status_code == 200, r.text
            fleet.append(m)
        join_s = (time.perf_counter() - t0) / max(machines - 1, 1)

        kinds: dict[str, int] = {}
        rounds = 0
        round_times: list[float] = []
        for _ in range(ops):
            m = rng.choice(fleet)
            k = _op(rng, m, jobs)
            kinds[k] = kinds.get(k, 0) + 1
            if rng.random() < 0.15:
                s = rng.choice(fleet)
                # A cloud folder copies files late and out of order: hide a random share of
                # the other machines' files from this round (they "arrive" later).
                held = _hold_back(rng, folder, s) if lag else []
                t = time.perf_counter()
                s.sync()
                round_times.append(time.perf_counter() - t)
                for hidden, real in held:
                    hidden.rename(real)
                rounds += 1
        passes = _settle(fleet)
        dumps = [_dump(m) for m in fleet]
        converged = all(d == dumps[0] for d in dumps[1:])
        differing = sorted({t for d in dumps[1:] for t in d if d[t] != dumps[0][t]})
        # A newcomer joins from the folder; then everyone syncs again and all must match.
        late = _Machine(base, "late")
        late.client.post("/sync/join", json={"folder": str(folder), "password": PASSWORD})
        fleet.append(late)
        _settle(fleet)
        final = [_dump(m) for m in fleet]
        late_ok = all(d == final[0] for d in final[1:])
        differing += sorted({t for d in final[1:] for t in d if d[t] != final[0][t]})
        checks = [_integrity(m) for m in fleet]
        files = list((folder / "changes").rglob("*.tlsync"))
        return {
            "machines": machines,
            "ops": ops,
            "seed": seed,
            "lag": lag,
            "kinds": dict(sorted(kinds.items())),
            "random_rounds": rounds,
            "settle_passes": passes,
            "converged": converged,
            "differing_tables": differing,
            "late_join_matches": late_ok,
            "orphans": sum(c["orphans"] for c in checks),
            "duplicates": sum(c["duplicates"] for c in checks),
            "audit_ok": all(c["audit_ok"] for c in checks),
            "audit_chains": max(c["chains"] for c in checks),
            "rows": {t: len(v) for t, v in dumps[0].items() if v},
            "files": len(files),
            "bytes": sum(f.stat().st_size for f in files),
            "join_s": join_s,
            "round_ms_p50": 1000 * sorted(round_times)[len(round_times) // 2] if round_times else 0,
            "round_ms_max": 1000 * max(round_times) if round_times else 0,
        }
    finally:
        for m in fleet:
            m.state.lock()
        vault_mod.KdfParams = original
        tmp.cleanup()


def _fast_kdf(original: type) -> type:
    from dataclasses import dataclass

    @dataclass(frozen=True)
    class EvalKdf(original):  # type: ignore[valid-type, misc]
        time_cost: int = 1
        memory_cost_kib: int = 8 * 1024
        parallelism: int = 1

    return EvalKdf


def report_section(results: list[dict[str, Any]]) -> list[str]:
    ok = all(
        r["converged"]
        and r["late_join_matches"]
        and not r["orphans"]
        and not r["duplicates"]
        and r["audit_ok"]
        for r in results
    )
    lines = [
        "## M8 — Multi-machine sync under concurrent edits",
        "",
        "Engines share one sync folder and edit the same synthetic data at the same time through"
        " the API (notes, tags with colliding names, the same candidates added to the same job"
        " on two machines, pipeline moves, pools, reminders, job status, erasures), syncing at"
        " random moments. Then all sync until nothing moves, every synchronised table is compared"
        " row by row, and a late computer joins from the folder.",
        "",
        f"**Result: {'all runs converged' if ok else 'NOT CONVERGED'}.**",
        "",
        "| Seed | Machines | Edits | Random syncs | Converged | Late joiner matches | Orphans |"
        " Duplicate keys | Audit chains verify | Change files | Size |",
        "|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for r in results:
        lines.append(
            f"| {r['seed']} | {r['machines']} | {r['ops']} | {r['random_rounds']} |"
            f" {'yes' if r['converged'] else 'NO: ' + ', '.join(r['differing_tables'])} |"
            f" {'yes' if r['late_join_matches'] else 'NO'} | {r['orphans']} | {r['duplicates']} |"
            f" {'yes' if r['audit_ok'] else 'NO'} ({r['audit_chains']}) | {r['files']} |"
            f" {r['bytes'] / 1024:.0f} KB |"
        )
    r0 = results[0]
    kinds = ", ".join(f"{k} {v}" for k, v in r0["kinds"].items())
    rows = ", ".join(f"{k} {v}" for k, v in r0["rows"].items() if k != "audit_log")
    lines += [
        "",
        f"- Edits in seed {r0['seed']}: {kinds}.",
        f"- Rows after convergence (seed {r0['seed']}): {rows}.",
        f"- Joining from the snapshot took {r0['join_s']:.2f} s per computer; a sync round took"
        f" {r0['round_ms_p50']:.0f} ms (median), {r0['round_ms_max']:.0f} ms at most.",
        "- Late delivery: before each random sync, about 30 % of the other machines' change"
        " files are hidden from that round, as a cloud folder that has not copied them yet"
        " would; each machine's files are read strictly in order, so a missing one pauses that"
        " machine until it arrives.",
        "- One folder on one disk is used here; real network shares and cloud folders were not"
        " tested.",
        "",
    ]
    return lines
