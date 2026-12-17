"""Comparison and decision room (Section 3.7): side-by-side view, AI evaluation of the
picked candidates, the pairwise tie-breaker, decision memos and their exports."""

from __future__ import annotations

import threading
from typing import Any

from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel, Field

from .. import audit
from ..errors import LocalOnlyMode
from ..jobs import compare, exports, match, memo, store
from ..state import EngineState
from .deps import engine

router = APIRouter()
DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


class PickBody(BaseModel):
    candidate_ids: list[str] = Field(min_length=compare.MIN_COMPARE, max_length=compare.MAX_COMPARE)


class EvaluateBody(PickBody):
    regenerate: bool = False


class PairBody(BaseModel):
    a_id: str
    b_id: str
    regenerate: bool = False


def _cloud(state: EngineState, what: str) -> None:
    """Fail fast, before anything is stored, when the cloud AI cannot be used."""
    if state.settings().local_only:
        raise LocalOnlyMode(f"Local-only mode is on: {what} needs the cloud AI.")
    state.provider_factory()  # raises LLMNotConfigured without an API key


def _background(state: EngineState, name: str, work) -> None:
    if state.autostart_workers:
        threading.Thread(target=work, name=name, daemon=True).start()
    else:
        work()


@router.post("/jobs/{job_id}/compare")
def view(job_id: str, body: PickBody, state: EngineState = Depends(engine)) -> dict[str, Any]:
    state.require_unlocked()
    return compare.comparison(
        state.db, job_id, body.candidate_ids, blind=state.settings().blind_mode
    )


@router.post("/jobs/{job_id}/compare/evaluate")
def evaluate(job_id: str, body: EvaluateBody, state: EngineState = Depends(engine)) -> dict:
    """AI evaluation (the same per-criterion scoring as a ranking run) of the picked
    candidates that have none for the job's current version — all of them on regenerate."""
    state.require_unlocked()
    job = store.get_job(state.db, job_id)
    ids = list(dict.fromkeys(body.candidate_ids))
    if not body.regenerate:
        ids = [
            cid for cid in ids
            if not (r := compare._latest_result(state.db, job["current_version_id"], cid))
            or r["status"] not in ("done", "pending", "running")
        ]  # fmt: skip
    if not ids:
        return {"run": None}
    _cloud(state, "the evaluation")
    settings = state.settings()
    llm = state.llm()
    prompt = state.prompts.get(match.PROMPT_NAME, match.PROMPT_VERSION)
    run = match.start_compare_run(state.search_context(), job_id, ids)

    def work() -> None:
        match.execute_run(state.db, llm, prompt, run["id"], language=settings.language,
                          use_cache=not body.regenerate)  # fmt: skip

    audit.record(
        state.db, "compare.evaluated", entity_type="job", entity_id=job_id,
        details={"run_id": run["id"], "candidates": len(ids)},
    )  # fmt: skip
    _background(state, "compare", work)
    return {"run": match.get_run(state.db, run["id"])}


@router.post("/jobs/{job_id}/pairwise")
def pairwise(job_id: str, body: PairBody, state: EngineState = Depends(engine)) -> dict:
    """The tie-breaker, in the background; poll GET /pairwise/{id}."""
    state.require_unlocked()
    _cloud(state, "the tie-breaker")
    settings = state.settings()
    pair_id = compare.start_pairwise(state.db, job_id, body.a_id, body.b_id)
    llm = state.llm()
    prompt = state.prompts.get(compare.PROMPT_NAME, compare.PROMPT_VERSION)

    def work() -> None:
        compare.run_pairwise(state.db, llm, prompt, pair_id, language=settings.language,
                             use_cache=not body.regenerate)  # fmt: skip

    audit.record(
        state.db, "compare.pairwise", entity_type="job", entity_id=job_id,
        details={"pairwise_id": pair_id},
    )  # fmt: skip
    _background(state, "pairwise", work)
    return compare.get_pairwise(state.db, pair_id)


@router.get("/pairwise/{pair_id}")
def get_pairwise(pair_id: str, state: EngineState = Depends(engine)) -> dict[str, Any]:
    return compare.get_pairwise(state.db, pair_id)


# --- decision memo and exports ---------------------------------------------------------------


class MemoBody(PickBody):
    recommended_id: str | None = None  # the hiring team's pick, which the memo then assesses
    regenerate: bool = False


def _file(data: bytes, media: str, name: str) -> Response:
    return Response(data, media_type=media,
                    headers={"Content-Disposition": f'attachment; filename="{name}"'})  # fmt: skip


@router.post("/jobs/{job_id}/memos")
def create_memo(job_id: str, body: MemoBody, state: EngineState = Depends(engine)) -> dict:
    state.require_unlocked()
    _cloud(state, "the decision memo")
    settings = state.settings()
    memo_id = memo.create(
        state.db, state.llm(), state.prompts.get(memo.PROMPT_NAME, memo.PROMPT_VERSION), job_id,
        body.candidate_ids, recommended_id=body.recommended_id, language=settings.language,
        use_cache=not body.regenerate,
    )  # fmt: skip
    audit.record(state.db, "memo.created", entity_type="job", entity_id=job_id,
                 details={"memo_id": memo_id})  # fmt: skip
    return memo.get(state.db, memo_id, blind=settings.blind_mode)


@router.get("/jobs/{job_id}/memos")
def list_memos(job_id: str, state: EngineState = Depends(engine)) -> dict[str, Any]:
    store.get_job(state.db, job_id)
    return {"items": memo.list_for_job(state.db, job_id)}


@router.get("/memos/{memo_id}")
def get_memo(memo_id: str, state: EngineState = Depends(engine)) -> dict[str, Any]:
    return memo.get(state.db, memo_id, blind=state.settings().blind_mode)


@router.get("/memos/{memo_id}/memo.pdf")
def memo_pdf(memo_id: str, state: EngineState = Depends(engine)) -> Response:
    m = memo.get(state.db, memo_id, blind=state.settings().blind_mode)
    audit.record(state.db, "memo.exported", entity_type="memo", entity_id=memo_id,
                 details={"format": "pdf"})  # fmt: skip
    return _file(memo.to_pdf(m), "application/pdf", "decision-memo.pdf")


@router.get("/memos/{memo_id}/memo.docx")
def memo_docx(memo_id: str, state: EngineState = Depends(engine)) -> Response:
    m = memo.get(state.db, memo_id, blind=state.settings().blind_mode)
    audit.record(state.db, "memo.exported", entity_type="memo", entity_id=memo_id,
                 details={"format": "docx"})  # fmt: skip
    return _file(memo.to_docx(m), DOCX, "decision-memo.docx")


@router.post("/jobs/{job_id}/compare.xlsx")
def compare_xlsx(job_id: str, body: PickBody, state: EngineState = Depends(engine)) -> Response:
    settings = state.settings()
    view = compare.comparison(state.db, job_id, body.candidate_ids, blind=settings.blind_mode)
    audit.record(state.db, "compare.exported", entity_type="job", entity_id=job_id)
    return _file(exports.comparison_xlsx(view, settings.language), exports.XLSX, "comparison.xlsx")


@router.get("/match-runs/{run_id}/shortlist.xlsx")
def shortlist_xlsx(run_id: str, state: EngineState = Depends(engine)) -> Response:
    settings = state.settings()
    items = match.run_results(state.db, run_id, settings.blind_mode, settings.language)
    audit.record(state.db, "shortlist.exported", entity_type="match_run", entity_id=run_id)
    return _file(exports.shortlist_xlsx(items, settings.language), exports.XLSX, "shortlist.xlsx")
