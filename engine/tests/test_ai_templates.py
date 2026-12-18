"""The built-in AI and data job templates, and the taxonomy entries they rely on."""

from __future__ import annotations

from talentlens_engine.jobs.ai_templates import AI_JOBS
from talentlens_engine.jobs.profile import proxy_warnings
from talentlens_engine.jobs.samples import SAMPLE_JOBS
from talentlens_engine.taxonomy import load_taxonomy


def test_ai_templates_are_valid_and_use_known_taxonomy_ids():
    tax = load_taxonomy()
    assert len(AI_JOBS) == 14
    titles = [j.title for j in AI_JOBS]
    assert len(set(titles)) == len(titles)
    assert not set(titles) & {j.title for j in SAMPLE_JOBS}
    for job in AI_JOBS:
        assert sum(c.weight for c in job.criteria) == 100
        assert job.must_haves() and all(c.check for c in job.must_haves())
        assert job.roles and all(r in tax.roles for r in job.roles)
        for c in job.criteria:
            if c.check:
                assert set(c.check.skills_all + c.check.skills_any) <= set(tax.skills)
        assert proxy_warnings(job) == []


def test_taxonomy_recognises_ai_titles_and_skills():
    tax = load_taxonomy()
    find = lambda idx, text: {h.target for h in idx.find(text)}  # noqa: E731
    assert "ai_engineer" in find(tax.occupation_index, "Senior AI Engineer")
    assert "ai_engineer" in find(tax.occupation_index, "مهندس ذكاء اصطناعي")
    assert "mlops_engineer" in find(tax.occupation_index, "MLOps Engineer")
    assert "llm_engineer" in find(tax.occupation_index, "Generative AI Engineer")
    skills = find(tax.skill_index, "Built RAG with LangChain and pgvector; fine-tuning with LoRA")
    assert {"rag", "llm_frameworks", "vector_databases", "fine_tuning"} <= skills


def test_load_ai_templates_endpoint(client, unlocked):
    created = client.post("/jobs/samples", params={"set": "ai"}).json()["created"]
    assert len(created) == 14
    assert client.post("/jobs/samples", params={"set": "ai"}).json()["created"] == []
    assert len(client.post("/jobs/samples").json()["created"]) == 5  # the sample set is separate
    items = client.get("/jobs", params={"limit": 50}).json()["items"]
    assert len(items) == 19 and {j["origin"] for j in items} == {"sample"}
    assert client.post("/jobs/samples", params={"set": "other"}).status_code == 422
