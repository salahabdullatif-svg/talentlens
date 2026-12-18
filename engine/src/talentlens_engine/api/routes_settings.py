from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from .. import audit
from ..security import secrets as sk
from ..settings_store import SYNC_FIELDS, AppSettings, SettingsStore
from ..state import EngineState
from .deps import engine

router = APIRouter()


@router.get("/settings")
def get_settings(state: EngineState = Depends(engine)) -> AppSettings:
    return state.settings()


@router.put("/settings")
def put_settings(body: AppSettings, state: EngineState = Depends(engine)) -> AppSettings:
    before = state.settings()
    # Sync is turned on and off through /sync, which checks the shared folder (M8).
    body = body.model_copy(update={k: getattr(before, k) for k in SYNC_FIELDS})
    saved = SettingsStore(state.db).save(body)
    changed = sorted(k for k, v in body.model_dump().items() if before.model_dump().get(k) != v)
    audit.record(state.db, "settings.updated", details={"changed": changed})
    if state.queue:
        state.queue.resume_blocked()  # e.g. local-only switched off or a higher cap
    return saved


class ApiKeyBody(BaseModel):
    api_key: str = Field(min_length=20, max_length=512)


def _key_status(state: EngineState) -> dict:
    key = state.secrets.get(sk.ANTHROPIC_API_KEY)
    return {"configured": bool(key), "hint": f"…{key[-4:]}" if key else None}


@router.get("/secrets/llm")
def llm_key_status(state: EngineState = Depends(engine)) -> dict:
    state.require_unlocked()
    return _key_status(state)


@router.put("/secrets/llm")
def set_llm_key(body: ApiKeyBody, state: EngineState = Depends(engine)) -> dict:
    state.require_unlocked()
    state.secrets.set(sk.ANTHROPIC_API_KEY, body.api_key.strip())
    audit.record(state.db, "secret.llm_key.set")
    if state.queue:
        state.queue.resume_blocked()
    return _key_status(state)


@router.delete("/secrets/llm")
def delete_llm_key(state: EngineState = Depends(engine)) -> dict:
    state.require_unlocked()
    state.secrets.delete(sk.ANTHROPIC_API_KEY)
    audit.record(state.db, "secret.llm_key.deleted")
    return _key_status(state)
