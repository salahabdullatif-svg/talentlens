"""Hiring workflow (M5): pipeline board, decision log with mandatory reasons, notes,
reminders, timeline, dashboard health and talent re-discovery. Synthetic data only."""

from __future__ import annotations

from datetime import date, timedelta

import pytest

from talentlens_engine.jobs import match
from talentlens_engine.jobs.samples import SAMPLE_JOBS
from talentlens_engine.workflow import pipeline


def _job(client, i: int = 1) -> str:
    return client.post("/jobs", json={"profile": SAMPLE_JOBS[i].model_dump()}).json()["id"]


def _top(state, i: int, n: int) -> list[str]:
    _, _, short = match.retrieve(state.search_context(), SAMPLE_JOBS[i], n)
    return [s["candidate_id"] for s in short]


def test_pipeline_moves_need_a_reason_and_are_logged(client, corpus):
    state, _ = corpus
    job_id = _job(client)
    ids = _top(state, 1, 4)
    r = client.post(f"/jobs/{job_id}/pipeline", json={"candidate_ids": ids, "source": "match"})
    assert r.json()["added"] == 4
    again = client.post(f"/jobs/{job_id}/pipeline", json={"candidate_ids": ids[:2] + ["nope"]})
    assert again.json()["added"] == 0 and again.json()["already"] == sorted(ids[:2])
    assert again.json()["unknown"] == ["nope"]
    board = client.get(f"/jobs/{job_id}/pipeline").json()
    assert board["total"] == 4 and len(board["columns"]["new"]) == 4
    assert board["stages"][0] == "new" and board["stages"][-1] == "on_hold"
    # The newest additions go to the top of New.
    card = board["columns"]["new"][0]
    assert card["name"] and card["last_reason"] == "source:match"

    no_reason = client.post(f"/applications/{card['id']}/move", json={"stage": "screened"})
    assert no_reason.status_code == 422 and no_reason.json()["error"]["code"] == "reason_required"
    blank = client.post(
        f"/applications/{card['id']}/move", json={"stage": "screened", "reason": "  "}
    )
    assert blank.status_code == 422
    ok = client.post(f"/applications/{card['id']}/move",
                     json={"stage": "screened", "reason": "Meets the SQL must-have"})  # fmt: skip
    assert ok.status_code == 200 and ok.json()["stage"] == "screened"
    bad = client.post(f"/applications/{card['id']}/move", json={"stage": "fired", "reason": "x"})
    assert bad.status_code == 422

    # Reordering inside a column is not a decision: no reason, no log entry.
    new_col = client.get(f"/jobs/{job_id}/pipeline").json()["columns"]["new"]
    last, first = new_col[-1], new_col[0]
    r = client.post(
        f"/applications/{last['id']}/move", json={"stage": "new", "before_id": first["id"]}
    )
    assert r.status_code == 200
    order = [c["id"] for c in client.get(f"/jobs/{job_id}/pipeline").json()["columns"]["new"]]
    assert order[0] == last["id"]

    log = client.get(f"/jobs/{job_id}/decisions").json()["items"]
    assert len(log) == 5  # four additions and one decision
    assert log[0]["from_stage"] == "new" and log[0]["to_stage"] == "screened"
    assert log[0]["reason"] == "Meets the SQL must-have" and log[0]["actor"] == "local-admin"
    # The decision log is append-only.
    with pytest.raises(Exception, match="append-only"):
        state.db.execute("UPDATE stage_events SET reason = 'edited'")

    apps = client.get(f"/candidates/{card['candidate_id']}/applications").json()["items"]
    assert [(a["job_id"], a["stage"]) for a in apps] == [(job_id, "screened")]

    # Blind mode hides names on the board and in the log.
    client.put("/settings", json={"blind_mode": True})
    assert all(
        c["name"] is None for c in client.get(f"/jobs/{job_id}/pipeline").json()["columns"]["new"]
    )
    assert all(e["name"] is None for e in client.get(f"/jobs/{job_id}/decisions").json()["items"])

    # A closed job takes no new candidates.
    client.post(f"/jobs/{job_id}/status", json={"status": "closed"})
    closed = client.post(f"/jobs/{job_id}/pipeline", json={"candidate_ids": _top(state, 1, 6)[4:]})
    assert closed.status_code == 422 and closed.json()["error"]["code"] == "job_closed"


def test_notes_reminders_timeline_and_health(client, corpus):
    state, _ = corpus
    job_id = _job(client)
    cid = _top(state, 1, 1)[0]
    app_id = client.post(f"/jobs/{job_id}/pipeline", json={"candidate_ids": [cid]}).json()[
        "application_ids"][0]  # fmt: skip
    client.post(f"/applications/{app_id}/move", json={"stage": "interview", "reason": "Strong SQL"})

    assert client.post(f"/candidates/{cid}/notes", json={"body": " "}).status_code == 422
    assert (
        client.post(f"/candidates/{cid}/notes", json={"body": "x", "rating": 6}).status_code == 422
    )
    n = client.post(f"/candidates/{cid}/notes",
                    json={"body": "Clear answers on Airflow.", "rating": 4, "job_id": job_id}).json()  # fmt: skip
    client.post(f"/candidates/{cid}/notes", json={"body": "Prefers Beirut office."})
    edited = client.put(
        f"/notes/{n['id']}", json={"body": "Clear answers on Airflow and dbt.", "rating": 5}
    )
    assert edited.json()["rating"] == 5
    assert len(client.get(f"/candidates/{cid}/notes").json()["items"]) == 2

    yesterday = (date.today() - timedelta(days=1)).isoformat() + "T09:00:00"
    nxt = (date.today() + timedelta(days=3)).isoformat() + "T09:00:00"
    assert (
        client.post(
            f"/candidates/{cid}/reminders", json={"due_at": "soon", "text": "x"}
        ).status_code
        == 422
    )
    due = client.post(
        f"/candidates/{cid}/reminders", json={"due_at": yesterday, "text": "Call back"}
    ).json()
    client.post(f"/candidates/{cid}/reminders", json={"due_at": nxt, "text": "Send the offer"})
    open_items = client.get("/reminders").json()["items"]
    assert [r["text"] for r in open_items] == ["Call back", "Send the offer"]
    health = client.get("/pipeline/health").json()
    assert health["reminders_due"] == 1
    job_health = next(j for j in health["jobs"] if j["job_id"] == job_id)
    assert job_health["counts"]["interview"] == 1 and job_health["active"] == 1
    client.post(f"/reminders/{due['id']}/done", json={"done": True})
    assert client.get("/pipeline/health").json()["reminders_due"] == 0

    board = client.get(f"/jobs/{job_id}/pipeline").json()
    card = board["columns"]["interview"][0]
    assert (
        card["notes"] == 2 and card["rating"] == 5.0 and card["next_reminder"].startswith(nxt[:10])
    )
    assert card["last_reason"] == "Strong SQL" and card["days_in_stage"] == 0 and not card["stale"]

    kinds = [e["kind"] for e in client.get(f"/candidates/{cid}/timeline").json()["items"]]
    assert {"created", "stage", "note", "reminder"} <= set(kinds)  # corpus has no files
    assert kinds[-1] == "created"

    # Stale cards are flagged after STALE_DAYS without a move.
    old = (date.today() - timedelta(days=pipeline.STALE_DAYS + 1)).isoformat()
    state.db.execute("UPDATE applications SET updated_at = ? WHERE id = ?", (old, app_id))
    assert client.get(f"/jobs/{job_id}/pipeline").json()["columns"]["interview"][0]["stale"]
    assert client.get("/pipeline/health").json()["stale"] == 1


def test_rediscovery_surfaces_strong_past_applicants(client, corpus):
    state, _ = corpus
    first = _job(client, 1)
    ids = _top(state, 1, 5)
    apps = client.post(f"/jobs/{first}/pipeline", json={"candidate_ids": ids}).json()[
        "application_ids"
    ]
    path = {
        0: ["screened", "shortlisted", "interview", "offer", "hired"],
        1: ["screened", "shortlisted", "interview", "rejected"],  # interviewed: counts
        2: ["screened", "rejected"],  # never interviewed: does not count
        3: ["screened"],  # not far enough
        4: ["screened", "shortlisted", "on_hold"],
    }
    for i, stages in path.items():
        for s in stages:
            client.post(f"/applications/{apps[i]}/move", json={"stage": s, "reason": "test"})
    # A new job of the same kind opens.
    second = _job(client, 1)
    res = client.get(f"/jobs/{second}/rediscovery").json()
    found = {it["candidate_id"]: it for it in res["items"]}
    assert set(found) == {ids[0], ids[1], ids[4]}
    assert found[ids[0]]["past_stage"]["stage"] == "hired"
    assert found[ids[0]]["past_stage"]["job_id"] == first
    assert all(it["prescore"] >= pipeline.REDISCOVERY_MIN_PRESCORE for it in res["items"])
    # Once added, they no longer show up; the source is recorded.
    client.post(
        f"/jobs/{second}/pipeline", json={"candidate_ids": [ids[0]], "source": "rediscovery"}
    )
    again = {it["candidate_id"] for it in client.get(f"/jobs/{second}/rediscovery").json()["items"]}
    assert again == {ids[1], ids[4]}
    # The original job shows none of its own applicants.
    assert client.get(f"/jobs/{first}/rediscovery").json()["items"] == []


def test_erasure_removes_workflow_records(client, corpus):
    state, _ = corpus
    job_id = _job(client)
    cid = _top(state, 1, 1)[0]
    app_id = client.post(f"/jobs/{job_id}/pipeline", json={"candidate_ids": [cid]}).json()[
        "application_ids"][0]  # fmt: skip
    client.post(f"/applications/{app_id}/move", json={"stage": "screened", "reason": "ok"})
    client.post(f"/candidates/{cid}/notes", json={"body": "note"})
    client.post(f"/candidates/{cid}/reminders", json={"due_at": "2030-01-01T09:00:00", "text": "r"})
    assert client.delete(f"/candidates/{cid}").status_code == 200
    for table in ("applications", "stage_events", "notes", "reminders"):
        n = state.db.query_one(f"SELECT count(*) AS n FROM {table} WHERE candidate_id = ?", (cid,))
        assert n["n"] == 0, table
