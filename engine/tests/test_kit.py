"""Interview kit and scorecards (M5): focus points chosen in code, questions screened for
protected topics in code, quotes located in the CV, Word export. Synthetic data only."""

from __future__ import annotations

import io
import json
import re

from docx import Document

from talentlens_engine.jobs.samples import SAMPLE_JOBS
from talentlens_engine.llm.provider import LLMProvider, ProviderCall, RawCompletion, Usage
from talentlens_engine.workflow import kit

from .test_compare import _ranked
from .test_jobs import _configure


class FakeKit(LLMProvider):
    """Writes one question per criterion (quoting a real CV line), one forbidden question and
    one invented quote, and anchors for all but the last criterion."""

    name = "fake"

    def __init__(self):
        self.calls: list[ProviderCall] = []

    def complete_json(self, call: ProviderCall) -> RawCompletion:
        self.calls.append(call)
        ids = re.findall(r"^- id: ([a-z0-9_]+) \|", call.system, flags=re.M)
        lines = [ln.strip() for ln in call.data_block.splitlines() if len(ln.strip()) > 12
                 and "<" not in ln]  # fmt: skip
        qs = [
            {
                "criterion_id": cid,
                "focus": "claim" if i else "gap",
                "question": f"Walk me through how [[NAME_1]] handled {cid}.",
                "why": "The CV mentions it briefly.",
                "quote": lines[i % len(lines)] if i else "A sentence that is not in the CV",
                "strong_answer": "Specific actions, scope and a measurable result.",
                "red_flags": ["Only generic statements"],
                "follow_ups": ["What would you do differently?"],
            }
            for i, cid in enumerate(ids)
        ]
        qs.append({"criterion_id": ids[0], "focus": "core", "question": "Are you married?",
                   "strong_answer": "-", "why": ""})  # fmt: skip
        qs.append({"criterion_id": ids[1], "focus": "core", "question": "كم عمرك الآن؟",
                   "strong_answer": "-", "why": ""})  # fmt: skip
        qs.append({"criterion_id": "unknown_id", "focus": "core", "question": "Q?",
                   "strong_answer": "-"})  # fmt: skip
        anchors = [{"criterion_id": cid, "level_1": "None", "level_2": "Partial",
                    "level_3": "Solid", "level_4": "Expert"} for cid in ids[:-1]]  # fmt: skip
        out = {"questions": qs, "scorecard": anchors,
               "interviewer_notes": "Probe [[NAME_1]]'s depth.", "confidence": 0.6}  # fmt: skip
        return RawCompletion(json.dumps(out, ensure_ascii=False), call.model, Usage(1200, 900),
                             "end_turn")  # fmt: skip


def test_kit_targets_gaps_screens_questions_and_scores(client, corpus):
    state, _ = corpus
    job = SAMPLE_JOBS[1]
    job_id, _, ids = _ranked(client, state, job, n=2)
    cid = ids[0]
    provider = FakeKit()
    _configure(state, provider)
    k = client.post(f"/candidates/{cid}/kits", json={"job_id": job_id})
    assert k.status_code == 200, k.text
    k = k.json()
    call = provider.calls[0]
    # Focus points come from code; the CV is de-identified.
    assert "Focus points computed by code" in call.system
    name = state.db.query_one("SELECT name FROM candidate_identity WHERE candidate_id = ?", (cid,))[
        "name"
    ]
    assert name not in call.data_block and name not in call.system
    assert {p["focus"] for p in k["focus_points"]} <= {"gap", "claim", "flag", "core"}
    n_crit = len(job.criteria)
    # Forbidden and unknown-criterion questions are dropped; the removals are counted.
    assert len(k["questions"]) == n_crit
    assert {r["topic"].lower() for r in k["removed_questions"]} == {"married", "كم عمرك"}
    assert not any("married" in q["question"].lower() for q in k["questions"])
    # Tokens become "the candidate"; invented quotes are dropped, real ones keep their span.
    assert all("[[" not in q["question"] for q in k["questions"])
    assert "المرشح" in k["questions"][0]["question"]  # output language: Arabic (default)
    assert k["questions"][0]["quote"] == "" and k["questions"][0]["quote_dropped"]
    assert all(q["quote_span"] for q in k["questions"][1:])
    # Every criterion has a scorecard row; the last has no anchors from the model.
    assert [r["criterion_id"] for r in k["scorecard"]] == [c.id for c in job.criteria]
    assert k["scorecard"][-1]["anchors"] is None and k["scorecard"][0]["anchors"]["4"] == "Expert"
    assert k["meta"]["prompt"] == "interview_kit" and k["meta"]["prompt_version"] == 1
    assert not k["stale"]

    # Cached unless regenerated.
    client.post(f"/candidates/{cid}/kits", json={"job_id": job_id})
    assert len(provider.calls) == 1
    client.post(f"/candidates/{cid}/kits", json={"job_id": job_id, "regenerate": True})
    assert len(provider.calls) == 2
    assert len(client.get(f"/candidates/{cid}/kits?job_id={job_id}").json()["items"]) == 3

    # Scorecards: 1-4 per criterion, weighted 0-100 over the rated ones.
    c0, c1 = job.criteria[0], job.criteria[1]
    bad = client.post(f"/kits/{k['id']}/scorecards",
                      json={"interviewer": "R. Haddad", "ratings": {c0.id: {"level": 5}}})  # fmt: skip
    assert bad.status_code == 422
    assert client.post(f"/kits/{k['id']}/scorecards", json={"interviewer": " "}).status_code == 422
    sc = client.post(f"/kits/{k['id']}/scorecards", json={
        "interviewer": "R. Haddad", "recommendation": "yes", "summary": "Solid.",
        "ratings": {c0.id: {"level": 4, "comment": "Great"}, c1.id: {"level": 1}, "x": {"level": 3}},
    }).json()  # fmt: skip
    expected = round(c0.weight * 1.0 / (c0.weight + c1.weight) * 100, 1)
    assert sc["score"] == expected and set(sc["ratings"]) == {c0.id, c1.id}
    sc2 = client.put(f"/kits/{k['id']}/scorecards/{sc['id']}", json={
        "interviewer": "R. Haddad", "recommendation": "strong_yes",
        "ratings": {c0.id: {"level": 4}, c1.id: {"level": 4}}}).json()  # fmt: skip
    assert sc2["score"] == 100.0
    assert len(client.get(f"/kits/{k['id']}").json()["scorecards"]) == 1

    # Feedback on a kit is stored with its AI run.
    fb = client.post(
        "/ai-feedback", json={"target_type": "kit", "target_id": k["id"], "note": "Q3 vague"}
    )
    assert fb.status_code == 200

    # Word export: questions, scorecard table, the candidate's name added locally.
    doc = Document(io.BytesIO(client.get(f"/kits/{k['id']}/kit.docx").content))
    text = "\n".join(p.text for p in doc.paragraphs)
    assert name in text and "الإجابة القوية" in text and len(doc.tables[0].rows) == n_crit + 1

    # A new job version makes the kit stale.
    profile = job.model_copy(update={"purpose": job.purpose + " Updated."})
    client.put(f"/jobs/{job_id}", json={"profile": profile.model_dump()})
    assert client.get(f"/kits/{k['id']}").json()["stale"]

    # Erasure removes kits, scorecards, their cache and feedback.
    client.delete(f"/candidates/{cid}")
    for table in ("interview_kits", "scorecards"):
        assert state.db.query_one(f"SELECT count(*) AS n FROM {table}")["n"] == 0
    assert (
        state.db.query_one("SELECT count(*) AS n FROM ai_feedback WHERE target_type = 'kit'")["n"]
        == 0
    )


def test_kit_needs_the_cloud_and_protected_topics_are_caught():
    for q in ("How old are you?", "Do you plan to have children?", "ما هي ديانتك؟",
              "Are you a native speaker of English?", "Where were you born?"):  # fmt: skip
        assert kit.protected_topic(q), q
    for q in ("Walk me through your last Airflow migration.", "كيف أدرت فريق المحاسبة؟",
              "Tell me about a time you missed a deadline."):  # fmt: skip
        assert kit.protected_topic(q) is None, q


def test_kit_refused_in_local_only_mode(client, corpus):
    state, _ = corpus
    job_id = client.post("/jobs", json={"profile": SAMPLE_JOBS[1].model_dump()}).json()["id"]
    cid = state.db.query_one("SELECT id FROM candidates LIMIT 1")["id"]
    client.put("/settings", json={"local_only": True})
    r = client.post(f"/candidates/{cid}/kits", json={"job_id": job_id})
    assert r.status_code == 409 and r.json()["error"]["code"] == "local_only_mode"
