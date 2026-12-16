import secrets as pysecrets

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from ..errors import LLMCallFailed
from ..llm.provider import ModelTier
from ..privacy.redact import Sanitizer
from ..state import EngineState
from .deps import engine

router = APIRouter(prefix="/llm")


class ConnectionCheck(BaseModel):
    status: str
    nonce: str


@router.post("/test")
def test_connection(state: EngineState = Depends(engine)) -> dict:
    """Live round-trip with the fast-tier model; proves key, model and schema output."""
    nonce = pysecrets.token_hex(4)
    prompt = state.prompts.get("connection_check", 1)
    result = state.llm().run(
        operation="connection_check",
        prompt=prompt,
        data=Sanitizer().sanitize(f"nonce: {nonce}"),
        output_model=ConnectionCheck,
        tier=ModelTier.FAST,
        max_tokens=512,
    )
    if result.value.status != "ok" or result.value.nonce != nonce:
        raise LLMCallFailed(
            "The model answered but did not echo the check value.", code="llm_check_mismatch"
        )
    return {
        "ok": True,
        "model": result.model,
        "prompt": f"{result.prompt_name}@v{result.prompt_version}",
        "latency_ms": result.latency_ms,
        "cost_usd": round(result.cost_usd, 6),
        "at": result.at,
    }


@router.get("/usage")
def usage(state: EngineState = Depends(engine)) -> dict:
    settings = state.settings()
    runs = state.db.query_one(
        "SELECT count(*) AS n FROM ai_runs WHERE substr(at,1,7) = strftime('%Y-%m','now')"
    )
    last_test = state.db.query_one(
        "SELECT max(at) AS at FROM ai_runs"
        " WHERE operation = 'connection_check' AND status = 'succeeded'"
    )
    return {
        "last_successful_test_at": last_test["at"] if last_test else None,
        "month_to_date_usd": round(state.llm().month_to_date_cost(), 4),
        "monthly_cap_usd": settings.llm.monthly_cap_usd,
        "runs_this_month": runs["n"] if runs else 0,
        "local_only": settings.local_only,
    }
