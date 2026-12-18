"""User accounts and roles (M8, ADR-055): key slots, sign-in, roles enforced by the engine,
hiring managers limited to their assigned jobs. Synthetic data only."""

from __future__ import annotations

import json

from talentlens_engine.jobs import match
from talentlens_engine.jobs.samples import SAMPLE_JOBS

from .conftest import PASSWORD

ADMIN_PW = "admin-pass-77"
REC_PW = "recruit-pass-88"
HM_PW = "manager-pass-99"


def _code(r) -> str:
    return r.json()["error"]["code"]


def _sign_in(client, username: str, password: str) -> dict:
    client.post("/vault/lock", json={})
    r = client.post("/vault/unlock", json={"username": username, "password": password})
    assert r.status_code == 200, r.text
    return r.json()


def _enable(client) -> None:
    if not client.get("/vault/status").json()["initialized"]:
        assert client.post("/vault/setup", json={"password": PASSWORD}).status_code == 200
    r = client.post("/users/enable", json={"username": "Admin ", "display_name": "Lina",
                                           "password": ADMIN_PW})  # fmt: skip
    assert r.status_code == 200, r.text
    assert r.json()["role"] == "admin" and r.json()["username"] == "admin"


def test_accounts_replace_the_master_password_with_key_slots(client, state):
    _enable(client)
    status = client.get("/vault/status").json()
    assert status["multi_user"] is True and status["user"]["username"] == "admin"
    vault = json.loads((state.data_dir / "vault.json").read_text())
    assert vault["format"] == 2 and len(vault["slots"]) == 1
    assert "admin" not in json.dumps(vault)  # names are not written in the file
    client.post("/vault/lock", json={})
    # The old master password no longer opens anything; a user name is now required.
    assert _code(client.post("/vault/unlock", json={"password": ADMIN_PW})) == "username_required"
    wrong = client.post("/vault/unlock", json={"username": "admin", "password": PASSWORD})
    assert _code(wrong) == "invalid_password"
    nobody = client.post("/vault/unlock", json={"username": "ghost", "password": ADMIN_PW})
    assert _code(nobody) == "invalid_password"
    ok = client.post("/vault/unlock", json={"username": "ADMIN", "password": ADMIN_PW})
    assert ok.json()["unlocked"] and ok.json()["user"]["role"] == "admin"
    # The audit log names the person.
    actors = {e["actor"] for e in client.get("/audit").json()["items"]}
    assert "admin" in actors


def test_users_admin_rules_and_passwords(client, state):
    _enable(client)
    r = client.post("/users", json={"username": "sam", "role": "recruiter", "password": REC_PW})
    sam = r.json()["id"]
    dup = client.post("/users", json={"username": "SAM", "role": "recruiter", "password": REC_PW})
    assert _code(dup) == "user_exists"
    weak = client.post("/users", json={"username": "x", "role": "recruiter", "password": "short"})
    assert _code(weak) == "weak_password"
    admin_id = client.get("/me").json()["user"]["id"]
    last = client.put(f"/users/{admin_id}", json={"role": "recruiter"})
    assert _code(last) == "last_admin"

    _sign_in(client, "sam", REC_PW)
    bad = client.post("/me/password", json={"current": "nope", "password": "new-pass-123"})
    assert _code(bad) == "invalid_password"
    assert client.post("/me/password",
                       json={"current": REC_PW, "password": "new-pass-123"}).status_code == 200  # fmt: skip
    _sign_in(client, "sam", "new-pass-123")

    _sign_in(client, "admin", ADMIN_PW)
    client.put(f"/users/{sam}", json={"active": False})
    client.post("/vault/lock", json={})
    off = client.post("/vault/unlock", json={"username": "sam", "password": "new-pass-123"})
    assert _code(off) == "invalid_password"
    # Turned back on, the account needs a new password from an Admin.
    _sign_in(client, "admin", ADMIN_PW)
    client.put(f"/users/{sam}", json={"active": True})
    client.post(f"/users/{sam}/password", json={"password": REC_PW})
    _sign_in(client, "sam", REC_PW)


def test_roles_are_enforced_by_the_engine(client, state):
    _enable(client)
    client.post("/users", json={"username": "sam", "role": "recruiter", "password": REC_PW})
    client.post("/users", json={"username": "hr", "role": "hr_manager", "password": REC_PW})
    _sign_in(client, "sam", REC_PW)
    assert client.get("/candidates").status_code == 200
    assert client.get("/jobs").status_code == 200
    assert client.get("/settings").status_code == 200
    for method, path in [("GET", "/audit"), ("PUT", "/settings"), ("POST", "/users"),
                         ("GET", "/fairness"), ("POST", "/backups"), ("GET", "/backups"),
                         ("PUT", "/secrets/llm"), ("DELETE", "/candidates/x")]:  # fmt: skip
        r = client.request(method, path, json={})
        assert r.status_code == 403 and _code(r) == "forbidden", (method, path)
    _sign_in(client, "hr", REC_PW)
    assert client.get("/audit").status_code == 200
    assert client.get("/users").status_code == 200
    assert client.post("/users", json={}).status_code == 403
    assert client.put("/settings", json={}).status_code == 403


def test_hiring_manager_sees_only_assigned_jobs_read_only(client, corpus):
    state, _ = corpus
    _enable(client)
    hm = client.post("/users", json={"username": "maya", "role": "hiring_manager",
                                     "password": HM_PW}).json()["id"]  # fmt: skip
    job1 = client.post("/jobs", json={"profile": SAMPLE_JOBS[1].model_dump()}).json()["id"]
    job2 = client.post("/jobs", json={"profile": SAMPLE_JOBS[2].model_dump()}).json()["id"]
    _, _, short = match.retrieve(state.search_context(), SAMPLE_JOBS[1], 3)
    inside = [s["candidate_id"] for s in short]
    client.post(f"/jobs/{job1}/pipeline", json={"candidate_ids": inside})
    outside = next(
        r["id"] for r in state.db.query("SELECT id FROM candidates") if r["id"] not in inside
    )
    rec = client.put(f"/jobs/{job1}/assignees", json={"user_ids": [hm]})
    assert [u["username"] for u in rec.json()["items"]] == ["maya"]
    not_hm = client.put(f"/jobs/{job1}/assignees",
                        json={"user_ids": [client.get("/me").json()["user"]["id"]]})  # fmt: skip
    assert _code(not_hm) == "invalid_user"

    me = _sign_in(client, "maya", HM_PW)["user"]
    assert me["role"] == "hiring_manager"
    assert client.get("/me").json()["jobs"] == [job1]
    assert [j["id"] for j in client.get("/jobs").json()["items"]] == [job1]
    assert client.get(f"/jobs/{job1}").status_code == 200
    assert client.get(f"/jobs/{job1}/pipeline").status_code == 200
    assert client.get(f"/candidates/{inside[0]}").status_code == 200
    for path in [f"/jobs/{job2}", f"/jobs/{job2}/pipeline", f"/candidates/{outside}",
                 "/candidates", "/reminders", "/insights/pool", "/audit"]:  # fmt: skip
        assert client.get(path).status_code == 403, path
    # View-only: no change, even on an assigned job.
    assert client.put(f"/jobs/{job1}", json={}).status_code == 403
    assert (
        client.post(f"/jobs/{job1}/pipeline", json={"candidate_ids": [outside]}).status_code == 403
    )
    assert client.post(f"/candidates/{inside[0]}/notes", json={"body": "x"}).status_code == 403


def test_backups_with_accounts_need_the_user_name(client, state, tmp_path):
    _enable(client)
    client.put("/settings", json={**client.get("/settings").json(), "backup_dir": str(tmp_path)})
    made = client.post("/backups").json()
    path = made["path"]
    r = client.post("/backups/verify", json={"path": path, "password": ADMIN_PW})
    assert _code(r) == "username_required"
    ok = client.post("/backups/verify",
                     json={"path": path, "password": ADMIN_PW, "username": "admin"})  # fmt: skip
    assert ok.status_code == 200 and ok.json()["integrity"] == "ok"
