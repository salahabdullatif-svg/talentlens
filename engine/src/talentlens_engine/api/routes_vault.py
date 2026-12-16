from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from ..state import EngineState
from .deps import engine

router = APIRouter(prefix="/vault")


class PasswordBody(BaseModel):
    password: str = Field(min_length=1, max_length=1024)
    remember: bool = False


class LockBody(BaseModel):
    forget_device: bool = False


def _status(state: EngineState) -> dict:
    return {
        "initialized": state.vault.initialized,
        "unlocked": state.unlocked,
        "keychain": state.keychain_available,
    }


@router.get("/status")
def status(state: EngineState = Depends(engine)) -> dict:
    return _status(state)


@router.post("/setup")
def setup(body: PasswordBody, state: EngineState = Depends(engine)) -> dict:
    state.setup(body.password, body.remember)
    return _status(state)


@router.post("/unlock")
def unlock(body: PasswordBody, state: EngineState = Depends(engine)) -> dict:
    state.unlock(body.password, body.remember)
    return _status(state)


@router.post("/lock")
def lock(body: LockBody, state: EngineState = Depends(engine)) -> dict:
    state.lock(forget_device=body.forget_device)
    return _status(state)
