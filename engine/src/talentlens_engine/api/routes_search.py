"""Search (Section 3.3), natural-language interpretation, the embedding model, saved
searches, tags and pools."""

from __future__ import annotations

import json
from typing import Any, Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field, ValidationError

from .. import audit
from ..errors import EngineError, LocalOnlyMode
from ..library.store import new_id, stable_id
from ..search.engine import search as run_search
from ..search.nl import PROMPT_NAME, PROMPT_VERSION, interpret_ai, interpret_rules
from ..search.query import Filters, SearchQuery
from ..state import EngineState
from ..taxonomy import load_taxonomy
from .deps import engine
from .routes_library import Conflict, NotFound
from .routes_sources import InvalidInput

router = APIRouter()

TAG_COLORS = ("slate", "blue", "green", "amber", "red", "violet", "teal", "pink")


# --- taxonomy & search ------------------------------------------------------------------


def _labels(item: dict) -> dict[str, str]:
    return {k: item[k] for k in ("en", "ar", "fr") if item.get(k)}


@router.get("/taxonomy")
def taxonomy() -> dict[str, Any]:
    """Labels for filter pickers. Static data, no candidate information."""
    tax = load_taxonomy()
    return {
        "version": tax.version,
        "roles": [{"id": r["id"], "isco": r["isco"], **_labels(r)} for r in tax.roles.values()],
        "isco": [{"code": u["code"], **_labels(u)} for u in tax.isco["units"]],
        "skills": [{"id": s["id"], "group": s["group"], **_labels(s)} for s in tax.skills.values()],
        "skill_groups": [{"id": k, **_labels(v)} for k, v in tax.skill_groups.items()],
        "countries": [{"code": c["code"], **_labels(c)} for c in tax.countries.values()],
        "regions": [
            {"id": k, "countries": v["countries"], **_labels(v)} for k, v in tax.regions.items()
        ],
        "languages": [{"code": lg["code"], **_labels(lg)} for lg in tax.languages.values()],
        "industries": [{"id": i["id"], **_labels(i)} for i in tax.industries.values()],
        "employer_groups": [{"id": k, **_labels(v)} for k, v in tax.employer_groups.items()],
    }


@router.post("/search")
def search(body: SearchQuery, state: EngineState = Depends(engine)) -> dict[str, Any]:
    return run_search(state.search_context(), body)


class InterpretBody(BaseModel):
    query: str = Field(min_length=1, max_length=1000)
    use_ai: bool = False


@router.post("/search/interpret")
def interpret(body: InterpretBody, state: EngineState = Depends(engine)) -> dict[str, Any]:
    """Turn a sentence into editable filter chips. The local rules always work; with
    `use_ai` the fast model reads the sentence instead (falls back to the rules when AI is
    unavailable, and says why)."""
    state.require_unlocked()
    fallback: str | None = None
    if body.use_ai:
        try:
            interp = interpret_ai(
                body.query, state.llm(), state.prompts.get(PROMPT_NAME, PROMPT_VERSION)
            )
            return {**interp.model_dump(), "fallback": None}
        except LocalOnlyMode:
            fallback = "local_only"
        except EngineError as e:
            fallback = e.code
    return {**interpret_rules(body.query).model_dump(), "fallback": fallback}


@router.get("/search/status")
def search_status(state: EngineState = Depends(engine)) -> dict[str, Any]:
    db = state.db
    row = db.query_one(
        "SELECT count(*) AS indexed,"
        " sum(embedded_version IS NOT NULL AND embedded_version = version_id) AS embedded"
        " FROM candidate_facets"
    )
    return {
        "indexed": row["indexed"],
        "embedded": row["embedded"] or 0,
        "pending_embeddings": state.embedding.pending() if state.embedding else 0,
        "indexing": state.indexing,
        "taxonomy_version": load_taxonomy().version,
        "model": state.models.status(),
        "semantic_ready": state.models.installed(),
    }


@router.get("/search/model")
def model_status(state: EngineState = Depends(engine)) -> dict[str, Any]:
    return state.models.status()


@router.post("/search/model/install")
def model_install(state: EngineState = Depends(engine)) -> dict[str, Any]:
    """Download the local embedding model (~570 MB) in the background. Requires the user's
    action: nothing is downloaded on its own."""
    state.models.install()
    if state.embedding:
        state.embedding.wake()
    return state.models.status()


@router.delete("/search/model")
def model_remove(state: EngineState = Depends(engine)) -> dict[str, Any]:
    if state.embedding:
        state.embedding.stop()
    state.models.remove()
    if state.vectors:
        state.vectors.invalidate()
    return state.models.status()


# --- saved searches ---------------------------------------------------------------------


class SavedSearchBody(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    query: dict[str, Any]  # what the search page shows: mode, text, chips, SearchQuery


def _saved_row(r: dict) -> dict[str, Any]:
    r["query"] = json.loads(r.pop("query_json"))
    return r


@router.get("/saved-searches")
def list_saved(state: EngineState = Depends(engine)) -> list[dict[str, Any]]:
    return [
        _saved_row(r)
        for r in state.db.query("SELECT * FROM saved_searches ORDER BY updated_at DESC")
    ]


@router.post("/saved-searches")
def create_saved(body: SavedSearchBody, state: EngineState = Depends(engine)) -> dict[str, Any]:
    _validate_saved(body.query)
    sid = new_id()
    state.db.execute(
        "INSERT INTO saved_searches (id, name, query_json) VALUES (?, ?, ?)",
        (sid, body.name.strip(), json.dumps(body.query, ensure_ascii=False)),
    )
    audit.record(state.db, "search.saved", entity_type="saved_search", entity_id=sid)
    return _saved_row(state.db.query_one("SELECT * FROM saved_searches WHERE id = ?", (sid,)))


def _validate_saved(query: dict[str, Any]) -> None:
    if "search" in query:
        try:
            SearchQuery.model_validate(query["search"])
        except ValidationError as e:
            raise InvalidInput("The saved query is not a valid search.") from e
    if len(json.dumps(query)) > 64_000:
        raise Conflict("The saved search is too large.", code="too_large")


@router.put("/saved-searches/{sid}")
def update_saved(
    sid: str, body: SavedSearchBody, state: EngineState = Depends(engine)
) -> dict[str, Any]:
    _validate_saved(body.query)
    cur = state.db.execute(
        "UPDATE saved_searches SET name = ?, query_json = ?,"
        " updated_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now') WHERE id = ?",
        (body.name.strip(), json.dumps(body.query, ensure_ascii=False), sid),
    )
    if cur.rowcount == 0:
        raise NotFound("Saved search not found.")
    return _saved_row(state.db.query_one("SELECT * FROM saved_searches WHERE id = ?", (sid,)))


@router.post("/saved-searches/{sid}/run")
def mark_run(sid: str, state: EngineState = Depends(engine)) -> dict[str, Any]:
    cur = state.db.execute(
        "UPDATE saved_searches SET last_run_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now')"
        " WHERE id = ?",
        (sid,),
    )
    if cur.rowcount == 0:
        raise NotFound("Saved search not found.")
    return {"ok": True}


@router.delete("/saved-searches/{sid}")
def delete_saved(sid: str, state: EngineState = Depends(engine)) -> dict[str, Any]:
    state.db.execute("DELETE FROM saved_searches WHERE id = ?", (sid,))
    return {"ok": True}


# --- tags ---------------------------------------------------------------------------------


class TagBody(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    color: Literal[TAG_COLORS] = "slate"  # type: ignore[valid-type]
    rule: Filters | None = None  # a smart tag: applies to whoever matches these filters


def _tag_row(r: dict, counts: dict[str, int]) -> dict[str, Any]:
    rule = r.pop("rule_json")
    r["rule"] = json.loads(rule) if rule else None
    r["smart"] = rule is not None
    r["count"] = counts.get(r["id"], 0)
    return r


def _clean_rule(rule: Filters | None) -> str | None:
    if rule is None:
        return None
    rule = rule.model_copy(update={"tags": [], "pool_id": None})
    if rule.is_empty():
        raise Conflict("A smart tag needs at least one filter.", code="empty_rule")
    return rule.model_dump_json()


def _tag_counts(state: EngineState) -> dict[str, int]:
    from ..search.engine import filter_sql

    counts = {
        r["tag_id"]: r["n"]
        for r in state.db.query(
            "SELECT tag_id, count(*) AS n FROM candidate_tags t"
            " JOIN candidate_facets f ON f.candidate_id = t.candidate_id GROUP BY tag_id"
        )
    }
    tax = load_taxonomy()
    for r in state.db.query("SELECT id, rule_json FROM tags WHERE rule_json IS NOT NULL"):
        where, params = filter_sql(Filters.model_validate_json(r["rule_json"]), tax)
        counts[r["id"]] = state.db.query_one(
            f"SELECT count(*) AS n FROM candidate_facets f WHERE {where}", tuple(params)
        )["n"]
    return counts


@router.get("/tags")
def list_tags(state: EngineState = Depends(engine)) -> list[dict[str, Any]]:
    counts = _tag_counts(state)
    return [_tag_row(r, counts) for r in state.db.query("SELECT * FROM tags ORDER BY name")]


def _unique_name(state: EngineState, name: str, tid: str | None = None) -> None:
    row = state.db.query_one("SELECT id FROM tags WHERE lower(name) = lower(?)", (name,))
    if row and row["id"] != tid:
        raise Conflict("A tag with this name already exists.", code="tag_exists")


@router.post("/tags")
def create_tag(body: TagBody, state: EngineState = Depends(engine)) -> dict[str, Any]:
    name = body.name.strip()
    _unique_name(state, name)
    tid = stable_id("tag", name.casefold())
    state.db.execute(
        "INSERT INTO tags (id, name, color, rule_json) VALUES (?, ?, ?, ?)",
        (tid, name, body.color, _clean_rule(body.rule)),
    )
    audit.record(state.db, "tag.created", entity_type="tag", entity_id=tid)
    return _tag_row(state.db.query_one("SELECT * FROM tags WHERE id = ?", (tid,)), {})


@router.put("/tags/{tid}")
def update_tag(tid: str, body: TagBody, state: EngineState = Depends(engine)) -> dict[str, Any]:
    name = body.name.strip()
    _unique_name(state, name, tid)
    rule = _clean_rule(body.rule)
    with state.db.transaction() as conn:
        cur = conn.execute(
            "UPDATE tags SET name = ?, color = ?, rule_json = ? WHERE id = ?",
            (name, body.color, rule, tid),
        )
        if cur.rowcount == 0:
            raise NotFound("Tag not found.")
        if rule is not None:  # a smart tag has no manual members
            conn.execute("DELETE FROM candidate_tags WHERE tag_id = ?", (tid,))
    return _tag_row(state.db.query_one("SELECT * FROM tags WHERE id = ?", (tid,)), {})


@router.delete("/tags/{tid}")
def delete_tag(tid: str, state: EngineState = Depends(engine)) -> dict[str, Any]:
    state.db.execute("DELETE FROM tags WHERE id = ?", (tid,))
    audit.record(state.db, "tag.deleted", entity_type="tag", entity_id=tid)
    return {"ok": True}


class MembersBody(BaseModel):
    candidate_ids: list[str] = Field(min_length=1, max_length=5000)


def _existing_candidates(state: EngineState, ids: list[str]) -> list[str]:
    rows = state.db.query(
        "SELECT id FROM candidates WHERE deleted_at IS NULL"
        " AND id IN (SELECT value FROM json_each(?))",
        (json.dumps(ids),),
    )
    return [r["id"] for r in rows]


def _manual_tag(state: EngineState, tid: str) -> None:
    row = state.db.query_one("SELECT rule_json FROM tags WHERE id = ?", (tid,))
    if not row:
        raise NotFound("Tag not found.")
    if row["rule_json"]:
        raise Conflict("Smart tags apply automatically.", code="smart_tag")


@router.post("/tags/{tid}/candidates")
def tag_candidates(
    tid: str, body: MembersBody, state: EngineState = Depends(engine)
) -> dict[str, Any]:
    _manual_tag(state, tid)
    ids = _existing_candidates(state, body.candidate_ids)
    with state.db.transaction() as conn:
        conn.executemany(
            "INSERT OR IGNORE INTO candidate_tags (tag_id, candidate_id) VALUES (?, ?)",
            [(tid, c) for c in ids],
        )
    return {"added": len(ids)}


@router.post("/tags/{tid}/candidates/remove")
def untag_candidates(
    tid: str, body: MembersBody, state: EngineState = Depends(engine)
) -> dict[str, Any]:
    _manual_tag(state, tid)
    with state.db.transaction() as conn:
        conn.executemany(
            "DELETE FROM candidate_tags WHERE tag_id = ? AND candidate_id = ?",
            [(tid, c) for c in body.candidate_ids],
        )
    return {"ok": True}


# --- pools & shortlists -----------------------------------------------------------------


class PoolBody(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    description: str | None = Field(default=None, max_length=2000)
    kind: Literal["pool", "shortlist"] = "pool"


_POOL_SELECT = (
    "SELECT p.*, (SELECT count(*) FROM pool_members m JOIN candidates c"
    " ON c.id = m.candidate_id AND c.deleted_at IS NULL WHERE m.pool_id = p.id) AS count"
    " FROM pools p"
)


@router.get("/pools")
def list_pools(state: EngineState = Depends(engine)) -> list[dict[str, Any]]:
    return state.db.query(f"{_POOL_SELECT} ORDER BY p.updated_at DESC")


@router.post("/pools")
def create_pool(body: PoolBody, state: EngineState = Depends(engine)) -> dict[str, Any]:
    pid = new_id()
    state.db.execute(
        "INSERT INTO pools (id, name, description, kind) VALUES (?, ?, ?, ?)",
        (pid, body.name.strip(), body.description, body.kind),
    )
    audit.record(state.db, "pool.created", entity_type="pool", entity_id=pid)
    return state.db.query_one(f"{_POOL_SELECT} WHERE p.id = ?", (pid,))


@router.put("/pools/{pid}")
def update_pool(pid: str, body: PoolBody, state: EngineState = Depends(engine)) -> dict[str, Any]:
    cur = state.db.execute(
        "UPDATE pools SET name = ?, description = ?, kind = ?,"
        " updated_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now') WHERE id = ?",
        (body.name.strip(), body.description, body.kind, pid),
    )
    if cur.rowcount == 0:
        raise NotFound("Pool not found.")
    return state.db.query_one(f"{_POOL_SELECT} WHERE p.id = ?", (pid,))


@router.delete("/pools/{pid}")
def delete_pool(pid: str, state: EngineState = Depends(engine)) -> dict[str, Any]:
    state.db.execute("DELETE FROM pools WHERE id = ?", (pid,))
    audit.record(state.db, "pool.deleted", entity_type="pool", entity_id=pid)
    return {"ok": True}


def _pool(state: EngineState, pid: str) -> None:
    if not state.db.query_one("SELECT 1 FROM pools WHERE id = ?", (pid,)):
        raise NotFound("Pool not found.")


@router.post("/pools/{pid}/candidates")
def add_to_pool(
    pid: str, body: MembersBody, state: EngineState = Depends(engine)
) -> dict[str, Any]:
    _pool(state, pid)
    ids = _existing_candidates(state, body.candidate_ids)
    with state.db.transaction() as conn:
        before = conn.execute(
            "SELECT count(*) FROM pool_members WHERE pool_id = ?", (pid,)
        ).fetchone()[0]
        conn.executemany(
            "INSERT OR IGNORE INTO pool_members (pool_id, candidate_id) VALUES (?, ?)",
            [(pid, c) for c in ids],
        )
        after = conn.execute(
            "SELECT count(*) FROM pool_members WHERE pool_id = ?", (pid,)
        ).fetchone()[0]
        conn.execute(
            "UPDATE pools SET updated_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now') WHERE id = ?",
            (pid,),
        )
    return {"added": after - before}


@router.post("/pools/{pid}/candidates/remove")
def remove_from_pool(
    pid: str, body: MembersBody, state: EngineState = Depends(engine)
) -> dict[str, Any]:
    _pool(state, pid)
    with state.db.transaction() as conn:
        conn.executemany(
            "DELETE FROM pool_members WHERE pool_id = ? AND candidate_id = ?",
            [(pid, c) for c in body.candidate_ids],
        )
    return {"ok": True}


class NoteBody(BaseModel):
    note: str | None = Field(default=None, max_length=2000)


@router.put("/pools/{pid}/candidates/{cid}")
def member_note(
    pid: str, cid: str, body: NoteBody, state: EngineState = Depends(engine)
) -> dict[str, Any]:
    cur = state.db.execute(
        "UPDATE pool_members SET note = ? WHERE pool_id = ? AND candidate_id = ?",
        (body.note, pid, cid),
    )
    if cur.rowcount == 0:
        raise NotFound("Not a member of this pool.")
    return {"ok": True}


@router.get("/candidates/{cid}/memberships")
def memberships(cid: str, state: EngineState = Depends(engine)) -> dict[str, Any]:
    """Manual tags and pools of one candidate (smart tags come with search results)."""
    db = state.db
    return {
        "tags": [
            r["tag_id"]
            for r in db.query("SELECT tag_id FROM candidate_tags WHERE candidate_id = ?", (cid,))
        ],
        "pools": db.query(
            "SELECT p.id, p.name, p.kind, m.note FROM pool_members m JOIN pools p"
            " ON p.id = m.pool_id WHERE m.candidate_id = ? ORDER BY p.name",
            (cid,),
        ),
    }
