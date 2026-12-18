"""Encrypted multi-machine sync (M8, ADR-056): several engines share one folder, edit the
same records at the same time, and must end with identical data. Synthetic data only."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from talentlens_engine.api.app import create_app, new_session_token
from talentlens_engine.config import Handshake
from talentlens_engine.errors import SyncError
from talentlens_engine.security.secrets import MemorySecretStore
from talentlens_engine.state import EngineState
from talentlens_engine.sync.engine import Folder
from talentlens_engine.sync.tables import INSERT_ONLY, LOCAL_COLUMNS, all_info

from .conftest import PASSWORD


@dataclass
class Machine:
    name: str
    state: EngineState
    client: TestClient

    def sync(self) -> dict:
        return self.state.sync.run_once()


def _machine(base: Path, name: str) -> Machine:
    hs = Handshake(token=new_session_token(), data_dir=base / name, keyring="memory")
    st = EngineState(hs, secret_store=MemorySecretStore())
    st.autostart_workers = False
    c = TestClient(create_app(st))
    c.headers["Authorization"] = f"Bearer {hs.token}"
    return Machine(name, st, c)


@pytest.fixture
def net(tmp_path, records):
    """Machine A with 40 synthetic candidates, connected to a sync folder."""
    from evaluation.search_corpus import load

    folder = tmp_path / "shared"
    a = _machine(tmp_path, "a")
    a.client.post("/vault/setup", json={"password": PASSWORD})
    load(a.state.db, records[:40])
    r = a.client.post("/sync/enable", json={"folder": str(folder)})
    assert r.status_code == 200, r.text
    machines = [a]

    def join(name: str, **creds) -> Machine:
        m = _machine(tmp_path, name)
        body = {"folder": str(folder), "password": PASSWORD, **creds}
        r = m.client.post("/sync/join", json=body)
        assert r.status_code == 200, r.text
        machines.append(m)
        return m

    yield folder, a, join
    for m in machines:
        m.state.lock()


def settle(*machines: Machine, rounds: int = 3) -> None:
    for _ in range(rounds):
        for m in machines:
            m.sync()


def dump(m: Machine) -> dict:
    """Every synchronised row, minus columns that are local by design."""
    db = m.state.db
    out = {}
    with db.transaction() as conn:
        infos = all_info(conn)
    for t, info in infos.items():
        cols = [c for c in info.columns if c not in LOCAL_COLUMNS.get(t, ())]
        order = ", ".join(info.pk)
        rows = db.query(f"SELECT {', '.join(cols)} FROM {t} ORDER BY {order}")
        if t in INSERT_ONLY:
            out[t] = sorted(r["id"] for r in rows)
        else:
            out[t] = [{k: (v.hex() if isinstance(v, bytes) else v) for k, v in r.items()}
                      for r in rows]  # fmt: skip
    return out


def _cands(m: Machine, n: int = 5) -> list[str]:
    return [
        r["id"] for r in m.state.db.query("SELECT id FROM candidates ORDER BY id LIMIT ?", (n,))
    ]


def test_join_copies_the_workspace_and_changes_flow_both_ways(net):
    folder, a, join = net
    b = join("b")
    assert b.client.get("/sync").json()["enabled"] is True
    assert len(b.state.db.query("SELECT id FROM candidates")) == 40
    # The search index was copied or rebuilt, so search works at once.
    hits = b.client.post("/search", json={"query": "", "limit": 5}).json()
    assert hits["total"] == 40
    devices = {a.state.sync.status()["device"], b.state.sync.status()["device"]}
    assert len(devices) == 2

    c1, c2 = _cands(a, 2)
    a.client.post(f"/candidates/{c1}/notes", json={"body": "Strong in SQL"})
    b.client.post(f"/candidates/{c2}/notes", json={"body": "Call back Monday"})
    settle(a, b)
    assert dump(a) == dump(b)
    bodies = {r["body"] for r in b.state.db.query("SELECT body FROM notes")}
    assert bodies == {"Strong in SQL", "Call back Monday"}
    # Each machine keeps its own audit chain; both verify on both machines.
    for m in (a, b):
        v = m.client.get("/audit/verify").json()
        assert v["ok"] is True and v["chains"] == 2


def test_concurrent_edits_converge(net):
    folder, a, join = net
    b = join("b")
    c = join("c")
    settle(a, b, c)
    x, y, z = _cands(a, 3)
    note = a.client.post(f"/candidates/{x}/notes", json={"body": "first"}).json()
    settle(a, b, c)
    # Same note edited on two machines before either syncs: one edit wins everywhere.
    a.client.put(f"/notes/{note['id']}", json={"body": "edited on A"})
    b.client.put(f"/notes/{note['id']}", json={"body": "edited on B"})
    # A candidate deleted on one machine while another adds a note to it: the delete wins.
    c.client.post(f"/candidates/{y}/notes", json={"body": "note on a deleted candidate"})
    a.client.delete(f"/candidates/{y}")
    # The same tag name created on two machines becomes one tag with both members.
    ta = a.client.post("/tags", json={"name": "Urgent"}).json()["id"]
    tb = b.client.post("/tags", json={"name": "Urgent"}).json()["id"]
    a.client.post(f"/tags/{ta}/candidates", json={"candidate_ids": [x]})
    b.client.post(f"/tags/{tb}/candidates", json={"candidate_ids": [z]})
    settle(c, b, a)
    da, db_, dc = dump(a), dump(b), dump(c)
    assert da == db_ == dc
    assert len(da["candidates"]) == 39 and len(da["notes"]) == 1 and len(da["tags"]) == 1
    # The note added on C to the deleted candidate reached A and B before it was removed.
    stones = a.state.db.query("SELECT tbl FROM sync_tombstones WHERE tbl = 'notes'")
    assert stones
    body = a.state.db.query_one("SELECT body FROM notes WHERE id = ?", (note["id"],))["body"]
    assert body in ("edited on A", "edited on B")
    assert not a.state.db.query("SELECT id FROM candidates WHERE id = ?", (y,))
    assert not a.state.db.query("SELECT id FROM notes WHERE candidate_id = ?", (y,))
    tags = a.state.db.query("SELECT id FROM tags WHERE name = 'Urgent'")
    assert len(tags) == 1 and tags[0]["id"] == min(ta, tb)
    members = {
        r["candidate_id"] for r in a.state.db.query("SELECT candidate_id FROM candidate_tags")
    }
    assert members == {x, z}


def test_accounts_and_roles_travel_with_sync(net):
    folder, a, join = net
    b = join("b")
    a.client.post("/users/enable", json={"username": "admin", "password": "admin-pass-77"})
    a.client.post("/users", json={"username": "rana", "role": "recruiter",
                                  "password": "rana-pass-55"})  # fmt: skip
    settle(a, b)
    vault = json.loads((b.state.data_dir / "vault.json").read_text())
    assert vault["format"] == 2 and len(vault["slots"]) == 2
    b.client.post("/vault/lock", json={})
    r = b.client.post("/vault/unlock", json={"username": "rana", "password": "rana-pass-55"})
    assert r.status_code == 200 and r.json()["user"]["role"] == "recruiter"
    # A third computer joins with an account, not the old master password.
    with pytest.raises(AssertionError):
        join("c")
    c = join("c", username="rana", password="rana-pass-55")
    assert c.client.get("/me").json()["role"] == "recruiter"
    assert c.client.post("/sync/now").status_code == 403  # sync settings are Admin-only


def test_change_files_are_encrypted_and_checked(net):
    folder, a, join = net
    b = join("b")
    secret = "Confidential remark 7731"
    cid = _cands(a, 1)[0]
    a.client.post(f"/candidates/{cid}/notes", json={"body": secret})
    a.sync()
    files = list((folder / "changes").rglob("*.tlsync"))
    assert files
    for f in list(folder.rglob("*")):
        if f.is_file():
            assert secret.encode() not in f.read_bytes()
    # A file moved to another position (or altered) is refused, not applied.
    dev = a.state.sync.status()["device"]
    seqs = Folder(folder).change_seqs(dev)
    last = Folder(folder).change_path(dev, seqs[-1])
    data = bytearray(last.read_bytes())
    data[-1] ^= 1
    last.write_bytes(bytes(data))
    with pytest.raises(SyncError):
        b.sync()
    assert not b.state.db.query("SELECT id FROM notes WHERE body = ?", (secret,))


def test_another_workspace_folder_is_refused(net, tmp_path):
    folder, a, join = net
    other = _machine(tmp_path, "other")
    other.client.post("/vault/setup", json={"password": PASSWORD})
    r = other.client.post("/sync/enable", json={"folder": str(folder)})
    assert r.json()["error"]["code"] == "sync_other_workspace"


def test_random_concurrent_edits_with_late_delivery_converge():
    """A smaller version of the M8 evaluation (`make eval` runs 3 × 600 edits)."""
    from evaluation import sync_eval

    r = sync_eval.run(ops=150, seed=5, candidates=30)
    assert r["converged"] and r["late_join_matches"], r["differing_tables"]
    assert r["orphans"] == 0 and r["duplicates"] == 0 and r["audit_ok"]
