"""Responsible-AI layer (M6): tamper-evident audit log, erasure leaves no trace, anonymization
keeps statistics only, retention policy, personal-data export, consent and self-ID, the
fairness monitor and blind review. Synthetic data only."""

from __future__ import annotations

import io
import json
import zipfile
from datetime import date, timedelta
from pathlib import Path

import pytest

from talentlens_engine import audit
from talentlens_engine.jobs.samples import SAMPLE_JOBS
from talentlens_engine.privacy import data, fairness, maintenance
from talentlens_engine.privacy.blind import mask_text

from .test_compare import _ranked

SRC = Path(__file__).resolve().parents[1] / "src" / "talentlens_engine"


def _identity(state, cid):
    return state.db.query_one("SELECT * FROM candidate_identity WHERE candidate_id = ?", (cid,))


def _dress(client, state, cid, job_id, email="lina.eval@example.test"):
    """Give a corpus candidate a CV file, contact details, history, a note and an email."""
    name = _identity(state, cid)["name"]
    text = f"{name}\nEmail: {email}\nDate of birth: 03/04/1990\nData engineer at Cedar Data"
    state.db.execute(
        "UPDATE candidate_identity SET emails_json = ? WHERE candidate_id = ?",
        (json.dumps([email]), cid),
    )
    state.db.execute(
        "INSERT INTO documents (id, sha256, filename, size_bytes, status, candidate_id, pages_json,"
        " file_type) VALUES (?, 'x', ?, 10, 'done', ?, ?, 'txt')",
        (f"doc-{cid}", f"{name}.txt", cid,
         json.dumps([{"number": 1, "text": text, "method": "text"}])),
    )  # fmt: skip
    state.db.execute(
        "INSERT INTO document_blobs (document_id, data) VALUES (?, ?)",
        (f"doc-{cid}", text.encode()),
    )
    app = client.post(f"/jobs/{job_id}/pipeline", json={"candidate_ids": [cid]}).json()
    client.post(f"/applications/{app['application_ids'][0]}/move",
                json={"stage": "shortlisted", "reason": "Strong SQL evidence"})  # fmt: skip
    client.post(f"/candidates/{cid}/notes", json={"body": f"Spoke with {name}", "rating": 4})
    client.post(f"/candidates/{cid}/reminders", json={"due_at": "2027-01-05T09:00",
                                                      "text": f"Call {name}"})  # fmt: skip
    tpl = next(t for t in client.get("/email/templates").json()["items"]
               if t["kind"] == "acknowledgment" and t["language"] == "en")  # fmt: skip
    client.post("/emails", json={"candidate_id": cid, "template_id": tpl["id"], "job_id": job_id,
                                 "values": {}})  # fmt: skip
    client.put(f"/candidates/{cid}/privacy", json={"consent_status": "given",
               "self_id": {"gender": "woman", "age_band": "30_44"}})  # fmt: skip
    return name, email


def _traces(state, needles: list[str]) -> list[str]:
    """Every table (FTS shadow tables included) whose rows still contain one of the needles;
    the audit log is allowed to keep ids."""
    hits = []
    tables = [r["name"] for r in state.db.query(
        "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'")]  # fmt: skip
    for t in tables:
        if t in ("audit_log",) or t.startswith("candidate_vectors"):
            continue
        try:
            rows = state.db.query(f'SELECT * FROM "{t}"')
        except Exception:  # virtual tables that cannot be scanned directly
            continue
        blob = json.dumps(rows, default=lambda b: b.decode("utf-8", "replace")
                          if isinstance(b, bytes) else str(b), ensure_ascii=False)  # fmt: skip
        hits += [f"{t}:{n}" for n in needles if n and n in blob]
    return hits


# --- audit log ------------------------------------------------------------------------------


def test_audit_log_is_chained_append_only_and_tamper_evident(unlocked):
    db = unlocked.db
    for i in range(5):
        audit.record(db, "test.event", details={"i": i, "text": "مرحبا"})
    v = audit.verify(db)
    assert v["ok"] and v["entries"] >= 6  # vault.created + 5
    with pytest.raises(Exception, match="append-only"):
        db.execute("UPDATE audit_log SET action = 'x'")
    with pytest.raises(Exception, match="append-only"):
        db.execute("DELETE FROM audit_log")
    # Someone edits the file outside the app (triggers removed): the chain shows it.
    db.execute("DROP TRIGGER audit_log_no_update")
    db.execute("UPDATE audit_log SET details_json = '{\"i\": 99}' WHERE action = 'test.event'"
               " AND details_json LIKE '%\"i\": 2%'")  # fmt: skip
    broken = audit.verify(db)
    assert not broken["ok"] and broken["reason"] == "altered"
    db.execute("DROP TRIGGER audit_log_no_delete")
    db.execute("DELETE FROM audit_log WHERE rowid = (SELECT max(rowid) - 1 FROM audit_log)")
    assert not audit.verify(db)["ok"]


def test_legacy_rows_are_sealed_once(unlocked):
    db = unlocked.db
    db.execute(
        "INSERT INTO audit_log (id, actor, action, details_json) VALUES ('old1', 'a', 'old', '{}')"
    )
    assert audit.verify(db)["reason"] == "unsealed"
    assert audit.seal_legacy(db) == 1 and audit.seal_legacy(db) == 0
    assert audit.verify(db)["ok"]


def test_audit_api_filters_verifies_and_exports(client, unlocked):
    client.put("/settings", json={**client.get("/settings").json(), "blind_mode": True})
    log = client.get("/audit", params={"action": "settings"}).json()
    assert log["total"] >= 1 and all(e["action"].startswith("settings") for e in log["items"])
    assert "vault.created" in log["actions"]
    assert client.get("/audit/verify").json()["ok"]
    csv = client.get("/audit/export.csv")
    assert csv.status_code == 200 and "settings.updated" in csv.text
    assert client.get("/audit", params={"action": "audit.exported"}).json()["total"] == 1


# --- erasure, anonymization, export ---------------------------------------------------------


def test_erasure_leaves_no_trace_outside_the_audit_ids(client, corpus):
    state, _ = corpus
    job_id, _, ids = _ranked(client, state, SAMPLE_JOBS[1], n=3)
    cid = ids[0]
    name, email = _dress(client, state, cid, job_id)
    client.put("/settings", json={**client.get("/settings").json(), "local_only": True})
    client.post("/assistant/ask", json={"question": f"What skills does {name} have?"})
    assert _traces(state, [cid, name, email])  # it is everywhere before
    assert client.delete(f"/candidates/{cid}").json() == {"status": "erased"}
    assert _traces(state, [cid, name, email]) == []
    entries = client.get("/audit", params={"entity_id": cid}).json()["items"]
    assert entries[0]["action"] == "candidate.erased"
    assert name not in json.dumps(entries) and email not in json.dumps(entries)
    assert audit.verify(state.db)["ok"]
    # The others are untouched.
    assert client.get(f"/candidates/{ids[1]}").status_code == 200


def test_anonymization_keeps_statistics_and_drops_identity(client, corpus):
    state, _ = corpus
    job_id, run, ids = _ranked(client, state, SAMPLE_JOBS[1], n=3)
    cid = ids[0]
    name, email = _dress(client, state, cid, job_id)
    before = state.db.query_one(
        "SELECT score, tier FROM match_results WHERE candidate_id = ? AND run_id = ?",
        (cid, run["id"]),
    )
    data.anonymize(state.db, cid, reason="test")
    assert _traces(state, [name, email]) == []
    c = client.get(f"/candidates/{cid}").json()
    assert c["identity"] is None and c["candidate"]["anonymized_at"] and c["documents"] == []
    assert all(e["employer"] is None and e["responsibilities"] == []
               for e in c["profile"]["experiences"])  # fmt: skip
    assert c["profile"]["skills"] and c["profile"]["derived"]["total_experience_months"] >= 0
    after = state.db.query_one(
        "SELECT score, tier, result_json FROM match_results WHERE candidate_id = ? AND run_id = ?",
        (cid, run["id"]),
    )
    assert (after["score"], after["tier"]) == (before["score"], before["tier"])
    crit = json.loads(after["result_json"])["criteria"]
    assert all(v["evidence"] == [] and v["rationale"] == "" for v in crit.values())
    # The decision log stays (stages and reasons), the person is still countable.
    log = client.get(f"/jobs/{job_id}/decisions").json()["items"]
    assert any(e["candidate_id"] == cid and e["to_stage"] == "shortlisted" for e in log)
    assert state.db.query_one("SELECT 1 AS ok FROM candidate_facets WHERE candidate_id = ?", (cid,))
    data.anonymize(state.db, cid)  # idempotent
    assert client.get("/audit", params={"action": "candidate.anonymized"}).json()["total"] == 1


def test_export_contains_everything_about_the_person(client, corpus):
    state, _ = corpus
    job_id, _, ids = _ranked(client, state, SAMPLE_JOBS[1], n=2)
    name, email = _dress(client, state, ids[0], job_id)
    r = client.get(f"/candidates/{ids[0]}/export.zip")
    assert r.status_code == 200 and r.headers["content-type"] == "application/zip"
    z = zipfile.ZipFile(io.BytesIO(r.content))
    d = json.loads(z.read("data.json"))
    assert d["identity"]["name"] == name and email in d["identity"]["emails"]
    assert d["decisions"][-1]["reason"] == "Strong SQL evidence"
    assert d["notes"][0]["body"] == f"Spoke with {name}" and d["emails"]
    assert d["self_identification"]["gender"] == "woman"
    assert d["match_results"][0]["score"] is not None
    assert any(n.startswith("files/") for n in z.namelist())
    assert client.get("/audit", params={"action": "candidate.exported"}).json()["total"] == 1


# --- retention ------------------------------------------------------------------------------


def test_retention_anonymizes_expired_keeps_active_and_holds_erases_withdrawn(client, corpus):
    state, _ = corpus
    job_id, _, ids = _ranked(client, state, SAMPLE_JOBS[1], n=4)
    a, b, c, d = ids
    old = "2020-01-01T00:00:00.000Z"
    state.db.execute(
        "UPDATE candidates SET updated_at = ?, created_at = ? WHERE id IN (?, ?, ?)",
        (old, old, a, b, c),
    )
    client.post(f"/jobs/{job_id}/pipeline", json={"candidate_ids": [b]})  # in process: kept
    state.db.execute("UPDATE applications SET updated_at = ? WHERE candidate_id = ?", (old, b))
    state.db.execute("UPDATE stage_events SET reason = reason WHERE 0")  # no-op, log untouched
    hold = (date.today() + timedelta(days=30)).isoformat()
    client.put(f"/candidates/{c}/privacy", json={"consent_status": "unknown", "hold_until": hold})
    client.put(f"/candidates/{d}/privacy", json={"consent_status": "withdrawn"})
    state.db.execute("UPDATE candidates SET updated_at = ? WHERE id IN (?, ?)", (old, b, c))
    plan = client.get("/privacy/retention").json()
    due = {i["candidate_id"]: i["reason"] for i in plan["items"]}
    assert due.get(a) == "retention_expired" and due.get(d) == "consent_withdrawn"
    assert b not in due and c not in due and plan["kept"]["hold"] >= 1
    old_others = plan["counts"]["total"]
    res = client.post("/privacy/retention/apply").json()
    assert res["processed"] == len(plan["items"])
    assert client.get(f"/candidates/{a}").json()["candidate"]["anonymized_at"]
    assert client.get(f"/candidates/{d}").status_code == 404  # withdrawn consent: erased
    assert client.get(f"/candidates/{b}").json()["candidate"]["anonymized_at"] is None
    assert client.get("/privacy/retention").json()["counts"]["total"] == old_others - 1
    # The daily job does not run twice the same day.
    assert maintenance.run_once(state.db, state.settings())["retention"] == 0
    assert client.get("/privacy/retention").json()["last_run"]["processed"] == res["processed"]


def test_retention_delete_action(client, corpus):
    state, _ = corpus
    cid = state.db.query_one("SELECT id FROM candidates LIMIT 1")["id"]
    state.db.execute(
        "UPDATE candidates SET updated_at = '2019-01-01T00:00:00Z' WHERE id = ?", (cid,)
    )
    s = client.get("/settings").json()
    client.put("/settings", json={**s, "retention_action": "delete"})
    assert client.post("/privacy/retention/apply").json()["processed"] >= 1
    assert client.get(f"/candidates/{cid}").status_code == 404


# --- consent, self-identification, fairness -------------------------------------------------


def test_self_identification_is_isolated_from_scoring_and_from_the_log(client, corpus):
    state, _ = corpus
    cid = state.db.query_one("SELECT id FROM candidates LIMIT 1")["id"]
    r = client.put(f"/candidates/{cid}/privacy", json={
        "consent_status": "given", "consent_note": "Email of 2026-12-01",
        "self_id": {"gender": "woman", "age_band": "45_plus", "nationality": "other"}})  # fmt: skip
    p = r.json()
    assert (
        p["consent_status"] == "given" and p["consent_at"] and p["self_id"]["age_band"] == "45_plus"
    )
    entry = client.get("/audit", params={"entity_id": cid,
                                         "action": "candidate.privacy_updated"}).json()["items"][0]  # fmt: skip
    assert "woman" not in json.dumps(entry) and "45_plus" not in json.dumps(entry)
    assert client.put(f"/candidates/{cid}/privacy",
                      json={"consent_status": "given", "hold_until": "soon"}).status_code == 422  # fmt: skip
    # Only the fairness monitor, the privacy routes and erasure/export read the table; sync
    # (M8) copies it, encrypted, to the workspace's other computers and reads nothing in it.
    readers = sorted(
        p.relative_to(SRC).as_posix()
        for p in SRC.rglob("*.py")
        if "candidate_self_id" in p.read_text(encoding="utf-8")
    )
    assert readers == [
        "api/routes_privacy.py",
        "privacy/data.py",
        "privacy/fairness.py",
        "sync/tables.py",
    ]
    # Clearing every answer removes the row.
    client.put(f"/candidates/{cid}/privacy", json={"consent_status": "given", "self_id": {}})
    assert client.get(f"/candidates/{cid}/privacy").json()["self_id"] is None


def _declare(state, ids, gender):
    for cid in ids:
        state.db.execute(
            "INSERT OR REPLACE INTO candidate_self_id (candidate_id, gender) VALUES (?, ?)",
            (cid, gender),
        )


def test_fairness_monitor_flags_four_fifths_and_needs_enough_people(client, corpus):
    state, _ = corpus
    job_id = client.post("/jobs", json={"profile": SAMPLE_JOBS[0].model_dump()}).json()["id"]
    ids = [r["id"] for r in state.db.query("SELECT id FROM candidates LIMIT 24")]
    women, men, other = ids[:10], ids[10:20], ids[20:24]
    _declare(state, women, "woman")
    _declare(state, men, "man")
    _declare(state, other, "other")
    apps = client.post(f"/jobs/{job_id}/pipeline", json={"candidate_ids": ids}).json()
    by_cid = dict(zip(ids, apps["application_ids"], strict=False))
    by_cid = {r["candidate_id"]: r["id"] for r in state.db.query(
        "SELECT id, candidate_id FROM applications WHERE job_id = ?", (job_id,))}  # fmt: skip
    for cid in women[:2] + men[:6] + other[:1]:
        client.post(f"/applications/{by_cid[cid]}/move",
                    json={"stage": "shortlisted", "reason": "Meets the must-haves"})  # fmt: skip
    # Someone shortlisted then rejected still counts as having advanced.
    client.post(f"/applications/{by_cid[women[0]]}/move",
                json={"stage": "rejected", "reason": "Accepted another offer"})  # fmt: skip
    rep = fairness.report(state.db, job_id, "gender")
    g = {x["group"]: x for x in rep["groups"]}
    assert (g["woman"]["n"], g["woman"]["selected"]) == (10, 2)
    assert (g["man"]["n"], g["man"]["selected"]) == (10, 6)
    assert g["woman"]["impact_ratio"] == pytest.approx(0.333, abs=0.001)
    assert g["woman"]["below_four_fifths"] and not g["man"]["below_four_fifths"]
    assert not g["other"]["comparable"] and g["other"]["impact_ratio"] is None  # 4 < 5
    assert rep["status"] == "warning" and rep["flagged"] == ["woman"]
    assert fairness.report(state.db, job_id, "age_band")["status"] == "insufficient"
    # Balanced outcomes: no flag.
    for cid in women[2:6]:
        client.post(f"/applications/{by_cid[cid]}/move",
                    json={"stage": "shortlisted", "reason": "Meets the must-haves"})  # fmt: skip
    assert fairness.report(state.db, job_id, "gender")["status"] == "ok"
    api = client.get(f"/fairness/jobs/{job_id}").json()
    assert [r["attribute"] for r in api["items"]] == list(fairness.ATTRIBUTES)
    snap = client.post(f"/fairness/jobs/{job_id}/snapshot").json()
    assert snap["snapshots"][0]["id"] == snap["id"]
    over = client.get("/fairness").json()["items"]
    assert any(o["job_id"] == job_id and o["status"] == "ok" for o in over)


# --- blind review ---------------------------------------------------------------------------


def test_mask_text_keeps_offsets_and_hides_identity():
    text = ("Rana Haddad\nEmail: rana@example.test | +961 70 123 456\n"
            "Date of birth: 03/04/1990\nNationality: Lebanese\nData engineer, Cedar Data 2019")  # fmt: skip
    out = mask_text(text, ["Rana Haddad", "Rana", "Haddad"])
    assert len(out) == len(text)
    for hidden in ("Rana", "Haddad", "rana@example.test", "70 123 456", "1990", "Lebanese"):
        assert hidden not in out
    assert out.endswith("Data engineer, Cedar Data 2019")
    assert out.index("Data engineer") == text.index("Data engineer")


def test_blind_mode_masks_documents_and_age_signals(client, corpus):
    state, _ = corpus
    job_id = client.post("/jobs", json={"profile": SAMPLE_JOBS[1].model_dump()}).json()["id"]
    cid = state.db.query_one(
        "SELECT c.id FROM candidates c JOIN candidate_versions v ON v.id = c.current_version_id"
        " WHERE json_array_length(v.profile_json, '$.education') > 0 LIMIT 1"
    )["id"]
    name, email = _dress(client, state, cid, job_id)
    client.put("/settings", json={**client.get("/settings").json(), "blind_mode": True})
    doc = client.get(f"/documents/doc-{cid}").json()
    page = doc["pages"][0]["text"]
    assert name not in page and email not in page and "1990" not in page
    assert "Data engineer at Cedar Data" in page and doc["filename"] == "CV.txt"
    img = client.get(f"/documents/doc-{cid}/pages/1.png")
    assert img.status_code == 409 and img.json()["error"]["code"] == "blind_mode"
    c = client.get(f"/candidates/{cid}").json()
    assert c["identity"] is None
    assert all(e["institution"] is None and e["start"] is None and e["end"] is None
               for e in c["profile"]["education"])  # fmt: skip
    views = client.get("/audit", params={"entity_id": cid, "action": "candidate.viewed"}).json()
    assert views["items"][0]["details"] == {"blind": True}
    assert client.get("/audit", params={"action": "document.viewed"}).json()["total"] == 1
