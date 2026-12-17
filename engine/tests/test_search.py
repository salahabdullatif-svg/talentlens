"""M2 search: taxonomy and classifier, boolean syntax, hybrid search, natural-language
interpretation, the protected-attribute guard, index upkeep, tags and pools.

All profiles are synthetic (evaluation/search_corpus.py)."""

from __future__ import annotations

import hashlib

import numpy as np
import pytest

from evaluation.search_corpus import TODAY, generate, load
from evaluation.search_gold import QUERIES
from talentlens_engine.search.embeddings import EmbeddingWorker
from talentlens_engine.search.engine import SearchContext, search
from talentlens_engine.search.nl import AiFilters, from_ai, interpret_rules
from talentlens_engine.search.query import Filters, SearchQuery, parse_boolean
from talentlens_engine.search.vectors import VectorIndex
from talentlens_engine.taxonomy import lemma, load_taxonomy, tokens
from talentlens_engine.taxonomy.classify import classify

N = 600


class HashEmbedder:
    """Test-only stand-in for the local model: a hashed bag of words. Similar wording
    gives similar vectors, which is all the ranking tests need."""

    name = "test-hash-256"
    dim = 256

    def embed(self, texts: list[str]) -> np.ndarray:
        out = np.zeros((len(texts), self.dim), dtype=np.float32)
        for i, text in enumerate(texts):
            for w in tokens(text):
                h = int.from_bytes(hashlib.blake2b(w.encode(), digest_size=4).digest(), "big")
                out[i, h % self.dim] += 1.0 if (h >> 16) & 1 else -1.0
            n = np.linalg.norm(out[i])
            out[i] /= n if n else 1.0
        return out


@pytest.fixture(scope="module")
def records():
    return generate(N)


@pytest.fixture
def corpus(unlocked, records):
    ids = load(unlocked.db, records)
    truth = {cid: t for cid, (_, _, t) in zip(ids, records, strict=True)}
    return unlocked, truth


def _all(ctx: SearchContext, q: SearchQuery) -> set[str]:
    got, off = set(), 0
    while True:
        r = search(ctx, q.model_copy(update={"limit": 200, "offset": off}))
        got |= {i["id"] for i in r["items"]}
        off += 200
        if off >= r["total"]:
            return got


# --- taxonomy & classifier --------------------------------------------------------------


def test_taxonomy_loads_and_matches_arabic_with_clitics():
    tax = load_taxonomy()
    assert tax.roles["data_engineer"]["isco"] == "2512"
    assert set(tax.region_countries("GCC")) == {"SA", "AE", "QA", "KW", "BH", "OM"}
    assert lemma("محاسبين") == "محاسب"
    assert {h.target for h in tax.skill_index.find("خبرة وبايثون وSQL")} == {"python", "sql"}
    assert [h.target for h in tax.occupation_index.find("محاسبين")] == ["accountant"]


def test_classifier_matches_synthetic_truth(records):
    tax = load_taxonomy()
    for profile, _name, truth in records[:200]:
        c = classify(profile, tax)
        assert c.role in truth.roles and set(c.roles) == set(truth.roles)
        assert c.current_country == truth.current_country
        assert set(truth.skills) <= set(c.skills)


# --- boolean syntax ----------------------------------------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        "python AND (spark OR airflow) NOT php",
        'title:"finance manager" skill:ifrs',
        "بايثون أو جافا ليس php",
        "analy* -intern",
        "((( unbalanced",
        '"',
    ],
)
def test_boolean_parser_never_fails(text):
    parsed = parse_boolean(text)
    assert parsed.fts is None or isinstance(parsed.fts, str)


def test_exclusion_only_query_becomes_not_in():
    parsed = parse_boolean("-php")
    assert not parsed.fts and parsed.exclude


# --- search ------------------------------------------------------------------------------


def test_keyword_search_crosses_languages(corpus):
    state, _ = corpus
    ctx = SearchContext(db=state.db, today=TODAY)
    en = _all(ctx, SearchQuery(text="python"))
    ar = _all(ctx, SearchQuery(text="بايثون"))
    assert en and en == ar


def test_filters_equal_ground_truth(corpus):
    state, truth = corpus
    ctx = SearchContext(db=state.db, today=TODAY)
    f = Filters(countries=["GCC"], min_years=5)
    got = _all(ctx, SearchQuery(filters=f))
    gcc = set(load_taxonomy().region_countries("GCC"))
    expected = {c for c, t in truth.items() if set(t.countries) & gcc and t.years >= 5}
    assert got == expected


def test_results_explain_why_they_matched(corpus):
    state, _ = corpus
    r = search(
        SearchContext(db=state.db, today=TODAY),
        SearchQuery(text="python", filters=Filters(min_years=3)),
    )
    assert r["items"]
    m = r["items"][0]["match"]
    assert m["keyword"] is True and m["years"] is True


def test_blind_mode_hides_and_does_not_search_names(corpus):
    state, _ = corpus
    name = state.db.query_one("SELECT name FROM candidate_identity LIMIT 1")["name"]
    first = name.split()[0]
    seen = search(SearchContext(db=state.db, blind=False), SearchQuery(text=f'"{first}"'))
    blind = search(SearchContext(db=state.db, blind=True), SearchQuery(text=f'"{first}"'))
    assert seen["total"] >= 1
    assert blind["total"] == 0
    listing = search(SearchContext(db=state.db, blind=True), SearchQuery())
    assert all(i["name"] is None for i in listing["items"])


def test_semantic_ranking_with_embeddings(corpus):
    state, _ = corpus
    vectors = VectorIndex(state.db)
    emb = HashEmbedder()
    worker = EmbeddingWorker(state.db, lambda: emb, vectors=vectors)
    while worker.run_once():
        pass
    assert worker.pending() == 0
    ctx = SearchContext(db=state.db, embedder=emb, vectors=vectors, today=TODAY)
    r = search(ctx, SearchQuery(semantic="nurse hospital patient care"))
    assert r["semantic"] is True and r["items"]
    assert r["items"][0]["match"]["similarity"] is not None
    # Meaning text only ranks: with filters, nobody outside them appears, nobody is lost.
    f = Filters(roles=["nurse"])
    ranked = _all(ctx, SearchQuery(semantic="intensive care", filters=f))
    plain = _all(ctx, SearchQuery(filters=f))
    assert ranked == plain


# --- natural language ---------------------------------------------------------------------


@pytest.mark.parametrize("gold", QUERIES, ids=[g.id for g in QUERIES])
def test_gold_queries(corpus, gold):
    state, truth = corpus
    interp = interpret_rules(gold.text)
    f = interp.query.filters.model_dump()
    assert {k: f.get(k) for k in gold.expect} == gold.expect
    assert len(interp.ignored) == gold.ignored
    got = _all(SearchContext(db=state.db, today=TODAY), interp.query)
    assert got == {c for c, t in truth.items() if gold.predicate(t)}


@pytest.mark.parametrize(
    "text",
    [
        "female accountants",
        "محاسبة متزوجة",
        "Lebanese nurses",
        "teachers aged 25-35",
        "مهندسون مسلمون",
        "engineers born after 1990",
    ],
)
def test_protected_attributes_never_become_filters(text):
    interp = interpret_rules(text)
    assert interp.ignored
    assert any(c.kind == "ignored" for c in interp.chips)
    f = interp.query.filters
    assert f.min_years is None and f.max_years is None  # an age range is not experience
    assert not f.countries and not f.languages


def test_ai_output_is_mapped_locally_and_protected_words_dropped():
    out = AiFilters(
        occupations=["data engineer"],
        skills=["python", "unknown-skill-xyz"],
        skills_mode="all",
        min_years=4,
        max_years=None,
        seniority="none",
        places=["Dubai"],
        place_scope="current",
        languages=[{"language": "arabic", "level": "native"}],
        education="none",
        industries=[],
        employer_groups=[],
        keywords=["cloud pipelines"],
        ignored_protected=["male"],
    )
    interp = from_ai("male data engineers in Dubai", out)
    f = interp.query.filters
    assert f.roles == ["data_engineer"]
    assert f.skills_all == ["python"]
    assert f.countries == ["AE"] and f.country_scope == "current"
    assert f.min_years == 4
    assert [(lg.code, lg.min_level) for lg in f.languages] == [("ar", 7)]
    assert interp.ignored == ["male"]
    assert "male" not in f.model_dump_json()


# --- API, index upkeep, tags and pools -----------------------------------------------------


def test_search_api_and_status(client, corpus):
    r = client.post("/search", json={"text": "python", "limit": 5})
    assert r.status_code == 200 and r.json()["total"] > 0
    s = client.get("/search/status").json()
    assert s["indexed"] == N and s["semantic_ready"] is False
    t = client.get("/taxonomy").json()
    assert any(x["id"] == "data_engineer" for x in t["roles"])


def test_interpret_api_falls_back_to_rules_in_local_only(client, corpus):
    client.put("/settings", json={"local_only": True})
    r = client.post("/search/interpret", json={"query": "محاسبين في الخليج", "use_ai": True})
    body = r.json()
    assert r.status_code == 200
    assert body["method"] == "rules"
    assert body["fallback"] in {"local_only", "llm_not_configured"}
    assert body["query"]["filters"]["countries"] == ["GCC"]


def test_erasure_removes_index_rows(client, corpus):
    state, _ = corpus
    cid = next(iter(_all(SearchContext(db=state.db), SearchQuery(text="python"))))
    assert client.delete(f"/candidates/{cid}").status_code == 200
    for table in ("candidate_facets", "candidate_facet_values"):
        row = state.db.query_one(
            f"SELECT count(*) AS n FROM {table} WHERE candidate_id = ?", (cid,)
        )
        assert row["n"] == 0
    assert cid not in _all(SearchContext(db=state.db), SearchQuery(text="python"))


def test_manual_and_smart_tags(client, corpus):
    state, truth = corpus
    manual = client.post("/tags", json={"name": "Call back", "color": "amber"}).json()
    ids = list(truth)[:3]
    assert client.post(f"/tags/{manual['id']}/candidates", json={"candidate_ids": ids}).json() == {
        "added": 3
    }
    got = client.post("/search", json={"filters": {"tags": [manual["id"]]}}).json()
    assert {i["id"] for i in got["items"]} == set(ids)
    assert all(manual["id"] in i["tags"] for i in got["items"])

    smart = client.post(
        "/tags", json={"name": "Senior Gulf", "rule": {"countries": ["GCC"], "min_years": 8}}
    ).json()
    assert smart["smart"] is True
    gcc = set(load_taxonomy().region_countries("GCC"))
    expected = {c for c, t in truth.items() if set(t.countries) & gcc and t.years >= 8}
    got = _all(SearchContext(db=state.db), SearchQuery(filters=Filters(tags=[smart["id"]])))
    assert got == expected
    tags = {t["id"]: t for t in client.get("/tags").json()}
    assert tags[smart["id"]]["count"] == len(expected)
    assert tags[manual["id"]]["count"] == 3
    # Smart tags apply by rule, never by hand.
    r = client.post(f"/tags/{smart['id']}/candidates", json={"candidate_ids": ids})
    assert r.status_code == 409
    assert client.post("/tags", json={"name": "call back"}).status_code == 409


def test_pools_and_saved_searches(client, corpus):
    _, truth = corpus
    pool = client.post("/pools", json={"name": "Finance Q1", "kind": "shortlist"}).json()
    ids = list(truth)[:5]
    r = client.post(f"/pools/{pool['id']}/candidates", json={"candidate_ids": ids + ids})
    assert r.json() == {"added": 5}
    got = client.post("/search", json={"filters": {"pool_id": pool["id"]}}).json()
    assert got["total"] == 5
    assert client.get("/pools").json()[0]["count"] == 5
    client.post(f"/pools/{pool['id']}/candidates/remove", json={"candidate_ids": ids[:2]})
    assert client.get("/pools").json()[0]["count"] == 3
    m = client.get(f"/candidates/{ids[2]}/memberships").json()
    assert m["pools"][0]["id"] == pool["id"]

    saved = client.post(
        "/saved-searches",
        json={"name": "Gulf finance", "query": {"mode": "nl", "search": {"text": "ifrs"}}},
    ).json()
    assert client.get("/saved-searches").json()[0]["query"]["search"]["text"] == "ifrs"
    bad = client.post("/saved-searches", json={"name": "x", "query": {"search": {"limit": 100000}}})
    assert bad.status_code == 422
    assert client.delete(f"/saved-searches/{saved['id']}").status_code == 200
