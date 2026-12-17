"""Talent assistant (M5): retrieval in code, de-identified records, citations checked in code,
local refusals beyond the data. Synthetic data only."""

from __future__ import annotations

import json
import re

from talentlens_engine.jobs.samples import SAMPLE_JOBS
from talentlens_engine.llm.provider import LLMProvider, ProviderCall, RawCompletion, Usage

from .test_compare import _ranked
from .test_jobs import _configure


class FakeAssistant(LLMProvider):
    """Answers from the records it is given: cites the first two candidate labels (one with a
    real quote, one with an invented quote) and one label that does not exist."""

    name = "fake"

    def __init__(self, refuse: bool = False):
        self.calls: list[ProviderCall] = []
        self.refuse = refuse

    def complete_json(self, call: ProviderCall) -> RawCompletion:
        self.calls.append(call)
        if self.refuse:
            out = {"answer": "", "citations": [], "refused": True, "refusal": "not_enough_data",
                   "confidence": 0.2}  # fmt: skip
        else:
            labels = re.findall(r"^\[(C\d+)\] (.+)$", call.data_block, flags=re.M)
            (a, text_a), (b, _) = labels[0], labels[min(1, len(labels) - 1)]
            quote = text_a.split("·", 1)[1].strip()[:40]
            out = {
                "answer": f"{a} is the strongest match [{a}]. {b} is close [{b}]. "
                          "Another one is good [C99].",
                "citations": [{"record": a, "quote": quote},
                              {"record": b, "quote": "led a team of 400 engineers"},
                              {"record": "J7", "quote": ""}],
                "refused": False, "refusal": "", "confidence": 0.7,
            }  # fmt: skip
        return RawCompletion(json.dumps(out, ensure_ascii=False), call.model, Usage(1500, 300),
                             "end_turn")  # fmt: skip


def _names(state) -> list[str]:
    return [r["name"] for r in state.db.query("SELECT name FROM candidate_identity") if r["name"]]


def test_best_candidates_answer_is_grounded_and_citations_checked(client, corpus):
    state, _ = corpus
    job_id, run, ids = _ranked(client, state, SAMPLE_JOBS[1], n=4)
    provider = FakeAssistant()
    _configure(state, provider)
    q = "Who are our three best candidates for the Data Engineer role and why?"
    m = client.post("/assistant/ask", json={"question": q}).json()
    assert m["mode"] == "answer" and not m["refused"]
    call = provider.calls[0]
    # The records: the job, its AI-evaluated candidates and coverage; nobody's name.
    assert '[J1] Job "Data Engineer"' in call.data_block
    assert "AI match for [J1]" in call.data_block and "[S1]" in call.data_block
    assert not any(n in call.data_block or n in call.system for n in _names(state))
    assert "Data Engineer" in call.system and "Output language" in call.system
    # Unknown labels are removed from the answer and listed; the invented quote is dropped.
    assert "[C99]" not in m["answer"] and m["invalid_citations"] == ["C99", "J7"]
    assert m["dropped_quotes"] == 1 and m["cited"] == ["C1", "C2"]
    assert m["citations"][0]["quote"] and m["citations"][1]["quote"] == ""
    assert not m["uncited"]
    # Labels resolve locally to the evaluated candidates, with names.
    recs = {r["label"]: r for r in m["records"]}
    assert recs["C1"]["candidate_id"] in ids and recs["C1"]["name"]
    assert recs["J1"]["job_id"] == job_id and recs["J1"]["title"] == "Data Engineer"
    assert m["meta"]["prompt"] == "rag_assistant" and m["meta"]["prompt_version"] == 1
    # The thread keeps both turns; follow-ups go to the same thread.
    m2 = client.post("/assistant/ask", json={"question": "And the best for Data Engineer with SQL?",
                                              "thread_id": m["thread_id"]}).json()  # fmt: skip
    turns = client.get(f"/assistant/threads/{m['thread_id']}").json()["items"]
    assert [t["role"] for t in turns] == ["user", "assistant", "user", "assistant"]
    assert m2["thread_id"] == m["thread_id"]
    # "Report error" on an answer is stored with the run it refers to.
    fb = client.post("/ai-feedback", json={"target_type": "assistant", "target_id": m["id"],
                                            "note": "C2 is not close"})  # fmt: skip
    assert fb.status_code == 200, fb.text
    assert state.db.query_one("SELECT ai_run_id FROM ai_feedback WHERE target_id = ?",
                              (m["id"],))["ai_run_id"] == m["ai_run_id"]  # fmt: skip
    assert client.get("/assistant/threads").json()["items"][0]["title"] == q
    # Blind mode hides names in the records.
    client.put("/settings", json={**client.get("/settings").json(), "blind_mode": True})
    turns = client.get(f"/assistant/threads/{m['thread_id']}").json()["items"]
    assert all(r.get("name") is None for r in turns[1]["records"])


def test_refuses_beyond_the_data_without_calling_the_model(client, corpus):
    state, _ = corpus
    client.post("/jobs", json={"profile": SAMPLE_JOBS[1].model_dump()})
    provider = FakeAssistant()
    _configure(state, provider)
    cases = {
        "What is the capital of France?": "outside_data",
        "How do I bake sourdough bread?": "outside_data",
        "ما هي عاصمة فرنسا؟": "outside_data",
        "Which female candidates are best for the Data Engineer role?": "protected_attribute",
        "أفضل المرشحين الذين أعمارهم أقل من 30 سنة": "protected_attribute",
    }
    for q, kind in cases.items():
        m = client.post("/assistant/ask", json={"question": q}).json()
        assert m["refused"] and m["refusal"] == kind, (q, m["refusal"])
        assert m["mode"] == "refused" and m["answer"] and m["records"] == []
    assert provider.calls == []
    # The model's own refusal is passed on with a message.
    _configure(state, FakeAssistant(refuse=True))
    m = client.post(
        "/assistant/ask", json={"question": "Which Data Engineer candidates speak Japanese?"}
    ).json()
    assert m["refused"] and m["refusal"] == "not_enough_data" and m["answer"]


def test_gap_question_local_only_and_named_candidate(client, corpus):
    state, _ = corpus
    _ranked(client, state, SAMPLE_JOBS[1], n=4)  # Data Engineer
    _ranked(client, state, SAMPLE_JOBS[4], n=4)  # Cybersecurity Engineer
    provider = FakeAssistant()
    _configure(state, provider)
    m = client.post("/assistant/ask", json={
        "question": "What is the most common skill gap among our engineering applicants?"}).json()  # fmt: skip
    block = provider.calls[0].data_block
    assert "Most frequent gaps among 8 AI-evaluated applicants for" in block
    assert "Whole archive: 800 active candidates" in block
    assert {r["title"] for r in m["records"] if r.get("job_id") and r["kind"] == "job"} == {
        "Data Engineer", "Cybersecurity Engineer"}  # fmt: skip

    # A name typed in the question is never sent; the person becomes a record.
    row = state.db.query_one("SELECT candidate_id, name FROM candidate_identity LIMIT 1")
    client.post("/assistant/ask", json={"question": f"What skills does {row['name']} have?"})
    call = provider.calls[-1]
    assert row["name"] not in call.system and row["name"] not in call.data_block
    assert "Candidate named in the question" in call.data_block

    # Local-only: the records found, no generated answer, no call.
    n = len(provider.calls)
    s = client.get("/settings").json()
    client.put("/settings", json={**s, "local_only": True})
    m = client.post(
        "/assistant/ask", json={"question": "Best candidates for Data Engineer?"}
    ).json()
    assert m["mode"] == "retrieval_only" and m["reason"] == "local_only" and m["answer"] == ""
    assert any(r["kind"] == "candidate" for r in m["records"]) and len(provider.calls) == n

    # Erasure removes conversations that cite or name the candidate.
    client.put("/settings", json={**s, "local_only": False})
    cited = client.post(
        "/assistant/ask", json={"question": f"Tell me about {row['name']}'s experience"}
    ).json()
    client.delete(f"/candidates/{row['candidate_id']}")
    assert client.get(f"/assistant/threads/{cited['thread_id']}").json()["items"] == []
    left = state.db.query("SELECT content_json FROM assistant_messages")
    assert not any(row["candidate_id"] in r["content_json"] or row["name"] in r["content_json"]
                   for r in left)  # fmt: skip
