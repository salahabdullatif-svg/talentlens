"""Gap heatmap, pool analytics, strategic recommendations and the skills trend (M4): counted in
code from the local index. Synthetic data only."""

from __future__ import annotations

import io
import json
from datetime import date

from talentlens_engine.jobs import insights
from talentlens_engine.jobs.profile import JobProfile
from talentlens_engine.jobs.samples import SAMPLE_JOBS
from talentlens_engine.search.engine import filter_sql
from talentlens_engine.taxonomy import load_taxonomy

from .test_jobs import FakeScorer, _configure


def _job(client, profile: JobProfile) -> str:
    return client.post("/jobs", json={"profile": profile.model_dump()}).json()["id"]


def test_heatmap_counts_checks_in_code_and_uses_ai_for_the_rest(client, corpus):
    state, _ = corpus
    job = SAMPLE_JOBS[1]
    job_id = _job(client, job)
    hm = client.get(f"/jobs/{job_id}/heatmap").json()
    assert hm["pool"] == 800 and hm["run_id"] is None
    tax = load_taxonomy()
    for c, cell in zip(job.criteria, hm["cells"], strict=True):
        if c.check:
            w, p = filter_sql(c.check, tax)
            n = state.db.query_one(
                f"SELECT count(*) AS n FROM candidate_facets f WHERE {w}", tuple(p)
            )["n"]
            assert (cell["source"], cell["meet"]) == ("index", n)
            assert cell["level"] == insights.level(n, insights.WELL_COVERED)
        else:
            assert cell["source"] == "none" and cell["level"] == "unknown"
    assert insights.level(0, 10) == "absent" and insights.level(3, 10) == "scarce"
    assert insights.level(10, 10) == "well_covered"
    _configure(state, FakeScorer())
    client.post(f"/jobs/{job_id}/match", json={"top_n": 6})
    hm = client.get(f"/jobs/{job_id}/heatmap").json()
    assert hm["run_id"] and hm["evaluated"] == 6
    ai = [c for c in hm["cells"] if c["source"] == "ai"]
    assert all(c["of"] == 6 and 0 <= c["meet"] <= 6 for c in ai)
    assert len(ai) == sum(1 for c in job.criteria if not c.check)
    overview = client.get("/insights/heatmap").json()["items"]
    assert [o["job_id"] for o in overview] == [job_id]


def test_pool_analytics_add_up_and_sources_track_good_matches(client, corpus):
    state, _ = corpus
    a = client.get("/insights/pool").json()
    assert a["total"] == 800
    assert sum(b["count"] for b in a["experience"]) == 800
    assert sum(s["count"] for s in a["seniority"]) == 800
    assert sum(e["count"] for e in a["education"]) == 800
    assert a["skills"] == sorted(a["skills"], key=lambda s: -s["count"])
    assert a["skills"][0]["label"] and a["languages"][0]["count"] > 0
    assert {s["channel"] for s in a["sources"]} == {"no_file"}
    _configure(state, FakeScorer())
    job_id = _job(client, SAMPLE_JOBS[1])
    client.post(f"/jobs/{job_id}/match", json={"top_n": 5})
    src = client.get("/insights/pool").json()["sources"][0]
    assert src["evaluated"] == 5 and 0 <= src["good_matches"] <= 5
    assert src["good_rate"] == round(src["good_matches"] / 5, 3)
    # Arabic labels when the interface is in Arabic.
    client.put("/settings", json={"language": "ar"})
    ar = client.get("/insights/pool").json()
    assert any("\u0600" <= ch <= "\u06ff" for ch in ar["geography"][0]["label"] or "")


def test_recommendations_hire_train_or_redefine(client, corpus):
    state, _ = corpus
    easy = _job(client, SAMPLE_JOBS[1])
    rec = client.get(f"/jobs/{easy}/recommendations").json()
    if rec["meet_all"] >= insights.HIRE_EXTERNALLY_MIN:
        assert rec["options"][0]["kind"] == "hire_externally"
    # A role nobody meets: the options say what relaxing would change.
    hard_profile = SAMPLE_JOBS[1].model_copy(deep=True)
    for c in hard_profile.criteria:
        if c.must_have and c.check:
            c.check = c.check.model_copy(update={"min_years": 30})
            break
    hard = _job(client, hard_profile)
    rec = client.get(f"/jobs/{hard}/recommendations").json()
    kinds = [o["kind"] for o in rec["options"]]
    assert rec["meet_all"] < insights.HIRE_EXTERNALLY_MIN and kinds[0] == "redefine_role"
    for o in rec["options"]:
        if o["kind"] == "redefine_role":
            assert o["to"] > o["from"]
    # Train: the closest candidate and the trainable gap to close.
    _configure(state, FakeScorer())
    client.post(f"/jobs/{easy}/match", json={"top_n": 3})
    trainable = next(c.id for c in SAMPLE_JOBS[1].criteria if c.trainable) if any(
        c.trainable for c in SAMPLE_JOBS[1].criteria) else SAMPLE_JOBS[1].criteria[-1].id  # fmt: skip
    row = state.db.query_one(
        "SELECT r.run_id, r.candidate_id, r.result_json FROM match_results r JOIN match_runs m"
        " ON m.id = r.run_id WHERE m.job_id = ? AND r.status = 'done' LIMIT 1", (easy,))  # fmt: skip
    res = json.loads(row["result_json"])
    res["gaps"], res["trainable_gaps"] = [trainable], [trainable]
    state.db.execute(
        "UPDATE match_results SET tier = 'stretch', result_json = ? WHERE run_id = ? AND candidate_id = ?",
        (json.dumps(res), row["run_id"], row["candidate_id"]),
    )
    rec = client.get(f"/jobs/{easy}/recommendations").json()
    train = next(o for o in rec["options"] if o["kind"] == "train")
    assert train["candidate"]["candidate_id"] == row["candidate_id"]
    assert train["candidate"]["gaps"][0]["criterion_id"] == trainable
    assert train["candidate"]["name"]
    client.put("/settings", json={"blind_mode": True})
    rec = client.get(f"/jobs/{easy}/recommendations").json()
    assert next(o for o in rec["options"] if o["kind"] == "train")["candidate"]["name"] is None


def test_skills_trend_compares_recent_and_earlier_cvs_with_job_demand(client, corpus):
    state, _ = corpus
    ids = [r["candidate_id"] for r in state.db.query(
        "SELECT candidate_id FROM candidate_facets ORDER BY rid")]  # fmt: skip
    old = ids[: len(ids) // 2]
    state.db.execute(
        "UPDATE candidates SET created_at = '2025-01-01T00:00:00Z' WHERE id IN"
        " (SELECT value FROM json_each(?))",
        (json.dumps(old),),
    )
    job_id = _job(client, SAMPLE_JOBS[1])
    t = insights.skills_trend(state.db, today=date(2026, 12, 1))
    assert (t["recent"], t["earlier"]) == (400, 400)
    asked = {s for c in SAMPLE_JOBS[1].criteria if c.check
             for s in c.check.skills_all + c.check.skills_any}  # fmt: skip
    radar = {r["id"]: r for r in t["radar"]}
    assert radar and all(r["jobs"] == 1 for r in t["radar"] if r["id"] in asked)
    any_skill = t["radar"][0]
    n_recent = state.db.query_one(
        "SELECT count(*) AS n FROM candidate_facet_values v JOIN candidates c ON c.id = v.candidate_id"
        " WHERE v.kind = 'skill' AND v.value = ? AND c.created_at >= '2026-06-04'", (any_skill["id"],))["n"]  # fmt: skip
    assert any_skill["recent_share"] == round(n_recent / 400, 4)
    assert all(e["change"] > 0 for e in t["emerging"])
    assert t["emerging"] == sorted(t["emerging"], key=lambda r: -r["change"])
    # Excel report with three sheets, right to left in Arabic.
    from openpyxl import load_workbook

    client.put("/settings", json={"language": "ar"})
    wb = load_workbook(io.BytesIO(client.get("/insights/report.xlsx").content))
    assert len(wb.worksheets) == 3 and all(ws.sheet_view.rightToLeft for ws in wb.worksheets)
    assert wb.worksheets[0].max_row == 1 + len(SAMPLE_JOBS[1].criteria)
    assert job_id
