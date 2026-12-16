from fastapi import APIRouter, Depends

from .. import __version__
from ..state import EngineState
from .deps import engine

router = APIRouter()


@router.get("/health")
def health(state: EngineState = Depends(engine)) -> dict:
    body: dict = {
        "status": "ok",
        "version": __version__,
        "vault": {
            "initialized": state.vault.initialized,
            "unlocked": state.unlocked,
            "keychain": state.keychain_available,
        },
    }
    if state.unlocked:
        body["database"] = {"schema": state.db.schema_version(), **state.db.capabilities()}
    return body
