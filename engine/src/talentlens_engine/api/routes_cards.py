"""Candidate Intelligence Card and "Report error" feedback on AI output."""

from __future__ import annotations

import json
import threading
from typing import Any, Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from .. import audit
from ..cards.card import PROMPT_NAME, PROMPT_VERSION, card_view, generate_card, start_card
from ..errors import LocalOnlyMode
from ..library.store import new_id
from ..state import EngineState
from .deps import engine
from .routes_library import NotFound

router = APIRouter()


@router.get("/candidates/{candidate_id}/card")
def get_card(candidate_id: str, state: EngineState = Depends(engine)) -> dict[str, Any]:
    return card_view(state.db, candidate_id)


class CardBody(BaseModel):
    regenerate: bool = False  # bypass the answer cache and sample again


@router.post("/candidates/{candidate_id}/card")
def create_card(
    candidate_id: str, body: CardBody, state: EngineState = Depends(engine)
) -> dict[str, Any]:
    """Generate the card in the background; poll GET for the result."""
    settings = state.settings()
    if settings.local_only:
        raise LocalOnlyMode("Local-only mode is on: the card needs the cloud AI.")
    started = start_card(state.db, candidate_id)
    llm, prompt = state.llm(), state.prompts.get(PROMPT_NAME, PROMPT_VERSION)

    def work() -> None:
        generate_card(
            state.db,
            llm,
            prompt,
            started["id"],
            language=settings.language,
            use_cache=not body.regenerate,
        )

    audit.record(
        state.db,
        "card.requested",
        entity_type="candidate",
        entity_id=candidate_id,
        details={"regenerate": body.regenerate},
    )
    if state.autostart_workers:
        threading.Thread(target=work, name="card", daemon=True).start()
    else:
        work()
    return {"id": started["id"], "status": "running"}


class FeedbackBody(BaseModel):
    target_type: Literal[
        "card",
        "extraction",
        "search_interpretation",
        "match",
        "pairwise",
        "memo",
        "kit",
        "assistant",
    ]
    # match: "<run id>:<candidate id>"
    target_id: str = Field(min_length=1, max_length=80)
    note: str = Field(min_length=1, max_length=4000)


@router.post("/ai-feedback")
def report_error(body: FeedbackBody, state: EngineState = Depends(engine)) -> dict[str, Any]:
    """'Report error' on an AI output. Stored locally with the run it refers to."""
    db = state.db
    run_id = None
    if body.target_type == "card":
        row = db.query_one("SELECT ai_run_id FROM candidate_cards WHERE id = ?", (body.target_id,))
        if not row:
            raise NotFound("Card not found.")
        run_id = row["ai_run_id"]
    elif body.target_type == "extraction":
        row = db.query_one(
            "SELECT ai_run_id FROM candidate_versions WHERE id = ?", (body.target_id,)
        )
        if not row:
            raise NotFound("Version not found.")
        run_id = row["ai_run_id"]
    elif body.target_type == "match":
        match_run, _, candidate = body.target_id.partition(":")
        row = db.query_one(
            "SELECT ai_run_id FROM match_results WHERE run_id = ? AND candidate_id = ?",
            (match_run, candidate),
        )
        if not row:
            raise NotFound("Evaluation not found.")
        run_id = row["ai_run_id"]
    elif body.target_type == "pairwise":
        row = db.query_one(
            "SELECT ai_run_ids_json FROM pairwise_results WHERE id = ?", (body.target_id,)
        )
        if not row:
            raise NotFound("Comparison not found.")
        run_id = (json.loads(row["ai_run_ids_json"]) or [None])[0]
    elif body.target_type == "memo":
        row = db.query_one("SELECT ai_run_id FROM decision_memos WHERE id = ?", (body.target_id,))
        if not row:
            raise NotFound("Memo not found.")
        run_id = row["ai_run_id"]
    elif body.target_type == "kit":
        row = db.query_one("SELECT ai_run_id FROM interview_kits WHERE id = ?", (body.target_id,))
        if not row:
            raise NotFound("Interview kit not found.")
        run_id = row["ai_run_id"]
    elif body.target_type == "assistant":
        row = db.query_one(
            "SELECT ai_run_id FROM assistant_messages WHERE id = ? AND role = 'assistant'",
            (body.target_id,),
        )
        if not row:
            raise NotFound("Answer not found.")
        run_id = row["ai_run_id"]
    fid = new_id()
    db.execute(
        "INSERT INTO ai_feedback (id, target_type, target_id, ai_run_id, note) VALUES (?,?,?,?,?)",
        (fid, body.target_type, body.target_id, run_id, body.note.strip()),
    )
    audit.record(db, "ai.feedback", entity_type=body.target_type, entity_id=body.target_id)
    return {"id": fid}
