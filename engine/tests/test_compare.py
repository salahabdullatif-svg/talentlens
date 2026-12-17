"""Comparison room (M4): side-by-side view with strengths and risks picked by code, AI
evaluation of picked candidates without touching the ranking, the pairwise tie-breaker run
in both orders, feedback and erasure. Deterministic test doubles; synthetic data only."""

from __future__ import annotations

import json
import re
import unicodedata

from talentlens_engine.jobs import compare
from talentlens_engine.jobs.compare import PairCriterion, PairOutput, combine
from talentlens_engine.jobs.samples import SAMPLE_JOBS
from talentlens_engine.llm.provider import LLMProvider, ProviderCall, RawCompletion, Usage

from .test_jobs import FakeScorer, _configure


class FakePair(LLMProvider):
    """Prefers the longer CV on every criterion (`biased`: always whichever is shown first)."""

    name = "fake"

    def __init__(self, biased: bool = False):
        self.calls: list[ProviderCall] = []
        self.biased = biased

    def complete_json(self, call: ProviderCall) -> RawCompletion:
        self.calls.append(call)
        ids = re.findall(r"^- id: ([a-z0-9_]+) \|", call.system, flags=re.M)
        body = call.data_block
        a, _, b = body.partition("=== CANDIDATE B ===")
        a = a.split("=== CANDIDATE A ===", 1)[1]
        la = [x.strip() for x in a.splitlines() if len(x.strip()) > 12]
        lb = [x.strip() for x in b.splitlines() if len(x.strip()) > 12]
        pick = "A" if self.biased or len(a) >= len(b) else "B"
        out = {
            "criteria": [
                {
                    "criterion_id": cid,
                    "better": pick,
                    "rationale": "Candidate A vs Candidate B.",
                    "evidence_a": la[:1],
                    "evidence_b": lb[:1],
                }  # fmt: skip
                for cid in ids
            ],
            "overall": pick,
            "summary": "Candidate A leads on depth; verify in interview.",
            "confidence": 0.6,
        }
        return RawCompletion(json.dumps(out), call.model, Usage(800, 300), "end_turn")


def _ranked(client, state, job, n=3):
    _configure(state, FakeScorer())
    job_id = client.post("/jobs", json={"profile": job.model_dump()}).json()["id"]
    run = client.post(f"/jobs/{job_id}/match", json={"top_n": n}).json()
    items = client.get(f"/match-runs/{run['id']}/results").json()["items"]
    return job_id, run, [it["candidate_id"] for it in items]


def test_comparison_view_scores_strengths_risks_and_blind_mode(client, corpus):
    state, _ = corpus
    job_id, _, ids = _ranked(client, state, SAMPLE_JOBS[1])
    assert (
        client.post(f"/jobs/{job_id}/compare", json={"candidate_ids": ids[:1]}).status_code == 422
    )
    view = client.post(f"/jobs/{job_id}/compare", json={"candidate_ids": ids}).json()
    assert [c["candidate_id"] for c in view["candidates"]] == ids
    for c in view["candidates"]:
        assert c["status"] == "done" and c["score"] is not None and c["name"]
        assert set(c["result"]["criteria"]) == {x.id for x in SAMPLE_JOBS[1].criteria}
        # The fake invents the first criterion's quote: flagged as a risk, never a strength.
        first = SAMPLE_JOBS[1].criteria[0].id
        assert any(
            r["code"] == "unsupported_score" and r["criterion_id"] == first for r in c["risks"]
        )
        assert all(s["criterion_id"] != first for s in c["strengths"])
    scores = sorted((c["score"] for c in view["candidates"]), reverse=True)
    assert len(view["close_pairs"]) == sum(
        1 for x, y in zip(scores, scores[1:], strict=False) if x - y <= 5
    )
    client.put("/settings", json={"blind_mode": True})
    blind = client.post(f"/jobs/{job_id}/compare", json={"candidate_ids": ids}).json()
    assert all(c["name"] is None for c in blind["candidates"])


def test_evaluate_picked_candidates_skips_evaluated_and_keeps_ranking(client, corpus):
    state, _ = corpus
    job_id, run, ids = _ranked(client, state, SAMPLE_JOBS[1], n=2)
    other = state.db.query_one(
        "SELECT id FROM candidates WHERE id NOT IN (SELECT value FROM json_each(?)) LIMIT 1",
        (json.dumps(ids),),
    )["id"]
    provider = FakeScorer()
    _configure(state, provider)
    res = client.post(
        f"/jobs/{job_id}/compare/evaluate", json={"candidate_ids": [*ids, other]}
    ).json()
    assert res["run"]["status"] == "done" and len(provider.calls) == 1  # only the new one
    assert client.get("/jobs").json()["items"][0]["last_run_id"] == run["id"]
    assert [r["id"] for r in client.get(f"/jobs/{job_id}/runs").json()["items"]] == [run["id"]]
    view = client.post(f"/jobs/{job_id}/compare", json={"candidate_ids": [*ids, other]}).json()
    assert all(c["status"] == "done" for c in view["candidates"])
    again = client.post(f"/jobs/{job_id}/compare/evaluate", json={"candidate_ids": ids}).json()
    assert again["run"] is None


def test_pairwise_runs_both_orders_and_names_never_leave(client, corpus):
    state, _ = corpus
    job_id, _, ids = _ranked(client, state, SAMPLE_JOBS[1], n=2)
    provider = FakePair()
    _configure(state, provider)
    pair = client.post(f"/jobs/{job_id}/pairwise", json={"a_id": ids[0], "b_id": ids[1]}).json()
    assert pair["status"] == "done", pair
    assert len(provider.calls) == 2
    first, second = (
        re.sub(r"</?data>", "", c.data_block).split("=== CANDIDATE B ===") for c in provider.calls
    )
    assert first[1].strip() == second[0].split("=== CANDIDATE A ===")[1].strip()  # swapped
    names = {r["name"] for r in state.db.query("SELECT name FROM candidate_identity")}
    assert not any(n and n in c.data_block for n in names for c in provider.calls)
    res = pair["result"]
    assert res["position_consistent"] and res["winner"] in ("A", "B")
    top = max(SAMPLE_JOBS[1].criteria, key=lambda c: c.weight)
    assert res["separator"] == top.id
    assert all(r["consistent"] for r in res["criteria"])
    assert any(q["verified"] for r in res["criteria"] for q in r["evidence_a"] + r["evidence_b"])
    assert "المرشح أ" in res["criteria"][0]["rationale"]
    view = client.post(f"/jobs/{job_id}/compare", json={"candidate_ids": ids}).json()
    assert view["pairwise"][0]["id"] == pair["id"]
    fb = client.post("/ai-feedback", json={"target_type": "pairwise", "target_id": pair["id"],
                                           "note": "Wrong side"})  # fmt: skip
    assert fb.status_code == 200
    run_ids = json.loads(state.db.query_one(
        "SELECT ai_run_ids_json FROM pairwise_results WHERE id = ?", (pair["id"],))["ai_run_ids_json"])  # fmt: skip
    assert client.delete(f"/candidates/{ids[0]}").status_code == 200
    assert not state.db.query("SELECT 1 FROM pairwise_results WHERE id = ?", (pair["id"],))
    assert not state.db.query("SELECT 1 FROM ai_feedback WHERE target_id = ?", (pair["id"],))
    for rid in run_ids:
        assert not state.db.query("SELECT 1 FROM ai_cache WHERE run_id = ?", (rid,))


def test_position_bias_yields_no_winner(client, corpus):
    state, _ = corpus
    job_id, _, ids = _ranked(client, state, SAMPLE_JOBS[1], n=2)
    _configure(state, FakePair(biased=True))
    pair = client.post(f"/jobs/{job_id}/pairwise", json={"a_id": ids[0], "b_id": ids[1]}).json()
    res = pair["result"]
    assert res["winner"] == "unclear" and not res["position_consistent"]
    assert res["separator"] is None and all(r["better"] == "unclear" for r in res["criteria"])


def test_pairwise_refused_without_cloud(client, corpus):
    state, _ = corpus
    job_id, _, ids = _ranked(client, state, SAMPLE_JOBS[1], n=2)
    client.put("/settings", json={"local_only": True})
    r = client.post(f"/jobs/{job_id}/pairwise", json={"a_id": ids[0], "b_id": ids[1]})
    assert r.status_code == 409
    assert not state.db.query("SELECT 1 FROM pairwise_results")


def test_combine_picks_the_heaviest_agreed_criterion():
    job = SAMPLE_JOBS[0]
    ids = [c.id for c in job.criteria]
    heavy = sorted(job.criteria, key=lambda c: -c.weight)

    def out(verdicts, overall):
        crits = [PairCriterion(criterion_id=i, better=verdicts.get(i, "equal"), rationale="",
                               evidence_a=[], evidence_b=[]) for i in ids]  # fmt: skip
        return PairOutput(criteria=crits, overall=overall, summary="", confidence=0.8)

    # Heaviest: the orders disagree. Second heaviest: B in both (swapped in the second).
    ab = out({heavy[0].id: "A", heavy[1].id: "B"}, "B")
    ba = out({heavy[0].id: "A", heavy[1].id: "A"}, "A")
    res = combine(job, ab, ba, lambda q: q, lambda q: q, str, str)
    assert res["winner"] == "B" and res["separator"] == heavy[1].id
    by = {r["criterion_id"]: r for r in res["criteria"]}
    assert by[heavy[0].id]["better"] == "unclear"
    assert compare.TIE_MARGIN == 5.0


class FakeMemo(LLMProvider):
    name = "fake"

    def __init__(self):
        self.calls: list[ProviderCall] = []

    def complete_json(self, call: ProviderCall) -> RawCompletion:
        self.calls.append(call)
        out = {
            "recommended": "#2",
            "headline": "نوصي بـ #2 لأنه الأقوى في المعايير الأساسية.",
            "reasoning": ["#2 يتفوق على #1 في الخبرة العملية (English C1)."],
            "risks": ["خبرة #2 في السحابة غير موثقة."],
            "next_steps": ["اختبار عملي لـ #2."],
            "confidence": 0.7,
        }
        return RawCompletion(json.dumps(out, ensure_ascii=False), call.model, Usage(900, 300),
                             "end_turn")  # fmt: skip


def test_memo_is_built_from_a_deidentified_brief_and_exports_open(client, corpus):
    import io

    import pymupdf
    from docx import Document
    from openpyxl import load_workbook

    state, _ = corpus
    job_id, run, ids = _ranked(client, state, SAMPLE_JOBS[1], n=3)
    provider = FakeMemo()
    _configure(state, provider)
    body = {"candidate_ids": ids, "recommended_id": ids[0]}
    m = client.post(f"/jobs/{job_id}/memos", json=body).json()
    brief = provider.calls[0].data_block
    rows = state.db.query("SELECT i.name, v.profile_json FROM candidate_identity i JOIN candidates c"
                          " ON c.id = i.candidate_id JOIN candidate_versions v"
                          " ON v.id = c.current_version_id")  # fmt: skip
    assert not any(r["name"] and r["name"] in brief for r in rows)
    assert "=== #1 ===" in brief and "leaning towards #1" in brief
    for r in rows:
        salary = json.loads(r["profile_json"]).get("expected_salary")
        assert not salary or salary not in brief
    assert m["recommended"] == "#2" and m["pick"] == "#1"
    assert m["display"]["#2"] == m["candidates"][1]["name"] and m["candidates"][1]["name"]
    assert m["evidence"] and all(e["quote"] for e in m["evidence"])
    assert m["model"] and m["prompt_version"] == 1 and m["at"]
    # The CEFR level "C1" survives; only #n labels are replaced by names.
    pdf = client.get(f"/memos/{m['id']}/memo.pdf")
    assert pdf.headers["content-type"] == "application/pdf"
    doc = pymupdf.open(stream=pdf.content, filetype="pdf")
    assert doc.page_count == 1
    # The text layer holds shaped (presentation) forms; NFKC maps them back.
    text = unicodedata.normalize("NFKC", doc[0].get_text())
    assert "مذكرة قرار" in text and m["candidates"][1]["name"] in text and "C1" in text
    assert "#2" not in text
    # Every Arabic letter maps back (the renderer's built-in fallback font wrote lam wrong).
    assert "الوظيفة" in text and "التوصية" in text
    fonts = doc[0].get_fonts()
    assert fonts and all(f[3].split("+")[-1].startswith("DejaVu Sans") for f in fonts)
    docx = Document(io.BytesIO(client.get(f"/memos/{m['id']}/memo.docx").content))
    all_text = "\n".join(p.text for p in docx.paragraphs)
    assert "التوصية" in all_text and "w:bidi" in docx.paragraphs[0]._p.xml
    # Blind mode applies to exports too.
    client.put("/settings", json={"blind_mode": True})
    blind = client.get(f"/memos/{m['id']}").json()
    assert blind["display"]["#2"] == "المرشح 2"
    assert m["candidates"][1]["name"] not in pymupdf.open(  # names are Latin here
        stream=client.get(f"/memos/{m['id']}/memo.pdf").content, filetype="pdf")[0].get_text()  # fmt: skip
    xl = client.post(f"/jobs/{job_id}/compare.xlsx", json={"candidate_ids": ids})
    wb = load_workbook(io.BytesIO(xl.content))
    ws = wb.worksheets[0]
    assert ws.sheet_view.rightToLeft and ws.cell(1, 2).value == "المرشح 1"
    assert isinstance(ws.cell(2, 2).value, float | int)
    short = load_workbook(io.BytesIO(client.get(f"/match-runs/{run['id']}/shortlist.xlsx").content))
    assert short.worksheets[0].max_row == 4
    assert client.get(f"/jobs/{job_id}/memos").json()["items"][0]["id"] == m["id"]
    # Erasure removes memos that name the candidate.
    assert client.delete(f"/candidates/{ids[0]}").status_code == 200
    assert client.get(f"/memos/{m['id']}").status_code == 404


def test_memo_needs_every_candidate_evaluated(client, corpus):
    state, _ = corpus
    job_id, _, ids = _ranked(client, state, SAMPLE_JOBS[1], n=2)
    other = state.db.query_one(
        "SELECT id FROM candidates WHERE id NOT IN (SELECT value FROM json_each(?)) LIMIT 1",
        (json.dumps(ids),),
    )["id"]
    _configure(state, FakeMemo())
    r = client.post(f"/jobs/{job_id}/memos", json={"candidate_ids": [*ids, other]})
    assert r.status_code == 422 and r.json()["error"]["code"] == "evaluate_first"
