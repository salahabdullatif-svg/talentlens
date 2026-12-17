"""Hybrid candidate search (Section 3.3): structured filters in SQL, keyword ranking with
FTS5 (BM25 over Arabic-normalized text) and semantic ranking with local embeddings,
fused with Reciprocal Rank Fusion.

- Keyword text (`text`) is a constraint: only candidates matching the boolean query are
  returned; semantic similarity re-ranks them.
- Meaning text (`semantic`, e.g. what is left of a natural-language query after filters
  were taken out) only ranks: it never removes a candidate that passed the filters. Its
  words also give a soft keyword ranking, so ranking still works without the model.
- With neither, the filtered set is ordered by `sort` in SQL.
Every result says which filters it matched; no hidden scoring.
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass
from datetime import date
from typing import Any

from ..db.database import Database
from ..taxonomy import Taxonomy, load_taxonomy, tokens
from .query import Filters, SearchQuery, parse_boolean
from .vectors import SHORTLIST, VectorIndex

RRF_K = 60
LEXICAL_LIMIT = 5000
SEMANTIC_TOP = 200  # without filters, how many nearest profiles a meaning query adds
# The index holds only active, non-deleted candidates (index.py), so filtering never needs
# the candidates table.
FROM = "FROM candidate_facets f"
_SORT = {"recent": "f.updated_at DESC", "experience": "f.experience_months DESC"}


@dataclass
class SearchContext:
    db: Database
    blind: bool = False
    embedder: Any = None  # Embedder | None
    vectors: VectorIndex | None = None
    today: date | None = None


def _expand_countries(codes: list[str], tax: Taxonomy) -> list[str]:
    out: list[str] = []
    for c in codes:
        out += tax.region_countries(c) if c in tax.regions else [c]
    return list(dict.fromkeys(out))


def smart_rules(db: Database) -> dict[str, Filters]:
    """Smart tags: tag id → the filters that define who carries it."""
    out = {}
    for r in db.query("SELECT id, rule_json FROM tags WHERE rule_json IS NOT NULL"):
        rule = Filters.model_validate_json(r["rule_json"])
        out[r["id"]] = rule.model_copy(update={"tags": [], "pool_id": None})
    return out


def filter_sql(
    f: Filters,
    tax: Taxonomy,
    today: date | None = None,
    smart: dict[str, Filters] | None = None,
) -> tuple[str, list[Any]]:
    """WHERE clause over `candidate_facets f`. Multi-valued
    facets use uncorrelated IN subqueries, which SQLite evaluates once. A smart tag in
    `f.tags` is replaced by its rule; rules cannot refer to tags or pools, so this does
    not recurse."""
    smart = smart or {}
    where = ["1 = 1"]
    params: list[Any] = []

    def having(kind: str, values: list[str], extra: str = "", extra_params: tuple = ()) -> None:
        marks = ",".join("?" * len(values))
        where.append(
            "f.candidate_id IN (SELECT candidate_id FROM candidate_facet_values"
            f" WHERE kind = ? AND value IN ({marks}){extra})"
        )
        params.extend([kind, *values, *extra_params])

    if f.roles:
        having("role", f.roles)
    if f.isco:
        where.append("(" + " OR ".join("f.isco LIKE ?" for _ in f.isco) + ")")
        params += [f"{c}%" for c in f.isco]
    for s in f.skills_all:
        having("skill", [s])
    if f.skills_any:
        having("skill", f.skills_any)
    if f.min_years is not None:
        where.append("f.experience_months >= ?")
        params.append(round(f.min_years * 12))
    if f.max_years is not None:
        where.append("f.experience_months <= ?")
        params.append(round(f.max_years * 12))
    if f.seniority_min is not None:
        where.append("f.seniority >= ?")
        params.append(f.seniority_min)
    if f.seniority_max is not None:
        where.append("f.seniority <= ?")
        params.append(f.seniority_max)
    if f.countries:
        codes = _expand_countries(f.countries, tax)
        if f.country_scope == "current":
            where.append(f"f.current_country IN ({','.join('?' * len(codes))})")
            params += codes
        elif f.country_scope == "experience":
            having("country", codes, " AND num > 0")
        else:
            having("country", codes)
    for lg in f.languages:
        having("language", [lg.code], " AND num >= ?", (lg.min_level,))
    if f.education_min is not None:
        where.append("f.education >= ?")
        params.append(f.education_min)
    if f.industries:
        having("industry", f.industries)
    if f.employer_groups:
        having("employer_group", f.employer_groups)
    for tag in f.tags:
        if tag in smart:
            rule_where, rule_params = filter_sql(smart[tag], tax, today)
            where.append(f"({rule_where})")
            params += rule_params
            continue
        where.append("f.candidate_id IN (SELECT candidate_id FROM candidate_tags WHERE tag_id = ?)")
        params.append(tag)
    if f.pool_id:
        where.append("f.candidate_id IN (SELECT candidate_id FROM pool_members WHERE pool_id = ?)")
        params.append(f.pool_id)
    if f.active_within_years is not None:
        where.append("f.latest_activity_year >= ?")
        params.append((today or date.today()).year - f.active_within_years)
    return " AND ".join(where), params


def _scope(expr: str, blind: bool) -> str:
    """In blind mode the name column is not searchable."""
    return f"{{titles skills body}} : ({expr})" if blind else expr


def _lexical(db: Database, expr: str, where: str, params: list[Any], blind: bool) -> list[int]:
    weights = (0.0 if blind else 2.0, LEXICAL_LIMIT)
    if where == "1 = 1":  # no filter: the full-text index alone
        rows = db.query(
            "SELECT rowid AS rid FROM candidate_fts WHERE candidate_fts MATCH ?"
            " ORDER BY bm25(candidate_fts, 3.0, 2.0, 1.0, ?) LIMIT ?",
            (_scope(expr, blind), *weights),
        )
        return [r["rid"] for r in rows]
    rows = db.query(
        "SELECT candidate_fts.rowid AS rid FROM candidate_fts"
        " JOIN candidate_facets f ON f.rid = candidate_fts.rowid"
        f" WHERE candidate_fts MATCH ? AND {where}"
        " ORDER BY bm25(candidate_fts, 3.0, 2.0, 1.0, ?) LIMIT ?",
        (_scope(expr, blind), *params, *weights),
    )
    return [r["rid"] for r in rows]


def _rank(ids: list[int]) -> dict[int, int]:
    return {rid: i for i, rid in enumerate(ids)}


def _filtered_rids(db: Database, where: str, params: list[Any]) -> list[int]:
    return [
        r["rid"]
        for r in db.query(
            f"SELECT f.rid {FROM} WHERE {where} ORDER BY f.experience_months DESC", tuple(params)
        )
    ]


def search(ctx: SearchContext, q: SearchQuery) -> dict[str, Any]:
    t0 = time.perf_counter()
    tax = load_taxonomy()
    db = ctx.db
    smart = smart_rules(db)
    where, params = filter_sql(q.filters, tax, ctx.today, smart)
    parsed = parse_boolean(q.text)
    if parsed.exclude:
        where += " AND f.rid NOT IN (SELECT rowid FROM candidate_fts WHERE candidate_fts MATCH ?)"
        params.append(_scope(parsed.exclude, ctx.blind))
    filtered = not q.filters.is_empty() or bool(parsed.exclude)
    meaning = q.semantic.strip()

    lexical: list[int] | None = None
    soft: list[int] = []
    semantic: list[int] = []
    similarity: dict[int, float] = {}
    semantic_used = False
    filtered_ids: list[int] | None = None

    if parsed.fts:
        lexical = _lexical(db, parsed.fts, where, params, ctx.blind)

    if meaning:
        words = [w for w in tokens(meaning) if len(w) > 1]
        if words:
            expr = " OR ".join(f'"{w}"' for w in dict.fromkeys(words))
            soft = _lexical(db, expr, where, params, ctx.blind)
        if ctx.embedder is not None and ctx.vectors is not None:
            semantic_used = True
            vec = ctx.embedder.embed([meaning])[0]
            if lexical is not None:
                pool: list[int] | None = lexical
            elif filtered:
                pool = filtered_ids = _filtered_rids(db, where, params)
            else:
                pool = None
            # Rank the nearest profiles; the rest of a large filtered set keeps its
            # keyword/default order (RRF only needs the top of each list).
            k = min(len(pool), SHORTLIST) if pool is not None else SEMANTIC_TOP
            hits = ctx.vectors.nearest(ctx.embedder.name, vec, pool, k)
            semantic = [rid for rid, _ in hits]
            similarity = dict(hits)

    ranked = lexical is not None or bool(meaning)
    scores: dict[int, float] = {}
    if not ranked:
        # Plain listing: SQL does the ordering and paging.
        order = _SORT.get(q.sort, "f.experience_months DESC")
        total = db.query_one(f"SELECT count(*) AS n {FROM} WHERE {where}", tuple(params))["n"]
        page = [
            r["rid"]
            for r in db.query(
                f"SELECT f.rid {FROM} WHERE {where} ORDER BY {order} LIMIT ? OFFSET ?",
                (*params, q.limit, q.offset),
            )
        ]
    else:
        if lexical is not None:
            candidates = lexical
        elif filtered:
            candidates = (
                filtered_ids if filtered_ids is not None else _filtered_rids(db, where, params)
            )
        else:
            candidates = list(dict.fromkeys([*soft, *semantic[:SEMANTIC_TOP]]))
        if q.sort == "relevance":
            ranks = [_rank(x) for x in (lexical or [], soft, semantic) if x]
            scores = {
                rid: sum(1.0 / (RRF_K + r[rid] + 1) for r in ranks if rid in r)
                for rid in candidates
            }
            ordered = sorted(candidates, key=lambda rid: -scores[rid])  # ties keep SQL order
        else:
            ordered = [
                r["rid"]
                for r in db.query(
                    f"SELECT f.rid {FROM} WHERE f.rid IN (SELECT value FROM json_each(?))"
                    f" ORDER BY {_SORT[q.sort]}",
                    (json.dumps(candidates),),
                )
            ]
        total = len(ordered)
        if lexical is not None and len(lexical) >= LEXICAL_LIMIT:
            # Only the best LEXICAL_LIMIT are ranked and pageable; report the true count.
            if where == "1 = 1":
                total = db.query_one(
                    "SELECT count(*) AS n FROM candidate_fts WHERE candidate_fts MATCH ?",
                    (_scope(parsed.fts or "", ctx.blind),),
                )["n"]
            else:
                total = db.query_one(
                    "SELECT count(*) AS n FROM candidate_fts JOIN candidate_facets f"
                    f" ON f.rid = candidate_fts.rowid WHERE candidate_fts MATCH ? AND {where}",
                    (_scope(parsed.fts or "", ctx.blind), *params),
                )["n"]
        page = ordered[q.offset : q.offset + q.limit]

    items = _hydrate(db, page, q.filters, tax, ctx.blind)
    if page and smart:
        page_json = json.dumps(page)
        for tag_id, rule in smart.items():
            rule_where, rule_params = filter_sql(rule, tax, ctx.today)
            hit = {
                r["id"]
                for r in db.query(
                    f"SELECT f.candidate_id AS id {FROM} WHERE"
                    f" f.rid IN (SELECT value FROM json_each(?)) AND {rule_where}",
                    (page_json, *rule_params),
                )
            }
            for item in items:
                if item["id"] in hit and tag_id not in item["tags"]:
                    item["tags"].append(tag_id)
    lex_rank, sem_rank = _rank(lexical or []), _rank(semantic)
    for item in items:
        rid = item.pop("rid")
        item["match"]["keyword"] = rid in lex_rank
        item["match"]["similarity"] = round(similarity[rid], 3) if rid in similarity else None
        item["match"]["semantic_rank"] = sem_rank[rid] + 1 if rid in sem_rank else None
        item["score"] = round(scores.get(rid, 0.0), 5)
    return {
        "items": items,
        "total": total,
        "took_ms": round((time.perf_counter() - t0) * 1000, 1),
        "semantic": semantic_used,
        "terms": parsed.terms,
        "blind": ctx.blind,
    }


def _matched(cls: dict, f: Filters, tax: Taxonomy) -> dict[str, Any]:
    countries = set(_expand_countries(f.countries, tax))
    wanted_skills = set(f.skills_all) | set(f.skills_any)
    return {
        "roles": [r for r in cls.get("roles", []) if r in f.roles],
        "isco": bool(f.isco) and any((cls.get("isco") or "").startswith(c) for c in f.isco),
        "skills": [s for s in cls.get("skills", {}) if s in wanted_skills],
        "countries": [c for c in cls.get("countries", []) if c in countries],
        "languages": [lg.code for lg in f.languages if lg.code in cls.get("languages", {})],
        "industries": [i for i in cls.get("industries", []) if i in f.industries],
        "employer_groups": [g for g in cls.get("employer_groups", []) if g in f.employer_groups],
        "years": f.min_years is not None or f.max_years is not None,
    }


def _hydrate(
    db: Database, rids: list[int], f: Filters, tax: Taxonomy, blind: bool
) -> list[dict[str, Any]]:
    if not rids:
        return []
    rows = db.query(
        "SELECT f.rid, f.candidate_id AS id, f.role, f.isco, f.seniority, f.experience_months,"
        " f.education, f.current_country, k.classification_json, c.headline, c.city,"
        " c.updated_at, c.confidence, i.name,"
        " (SELECT count(*) FROM review_items r WHERE r.candidate_id = c.id AND r.status = 'open')"
        " AS open_reviews,"
        " (SELECT json_group_array(tag_id) FROM candidate_tags t WHERE t.candidate_id = c.id)"
        " AS tags_json"
        " FROM candidate_facets f JOIN candidates c ON c.id = f.candidate_id"
        " JOIN candidate_classification k ON k.rid = f.rid"
        " LEFT JOIN candidate_identity i ON i.candidate_id = c.id"
        " WHERE f.rid IN (SELECT value FROM json_each(?))",
        (json.dumps(rids),),
    )
    by_rid = {r["rid"]: r for r in rows}
    out = []
    for rid in rids:
        r = by_rid.get(rid)
        if not r:
            continue
        cls = json.loads(r.pop("classification_json"))
        match = _matched(cls, f, tax)
        skills = list(cls.get("skills", {}))
        skills.sort(key=lambda s: s not in match["skills"])  # stable: matched first
        r["skills"] = skills[:8]
        r["languages"] = cls.get("languages", {})
        r["countries"] = cls.get("countries", [])
        r["tags"] = json.loads(r.pop("tags_json") or "[]")
        r["match"] = match
        if blind:
            r["name"] = None
        out.append(r)
    return out
