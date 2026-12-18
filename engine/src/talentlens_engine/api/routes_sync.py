"""Encrypted sync between computers through a shared folder (M8, ADR-056)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from .. import audit
from ..errors import SyncError
from ..settings_store import SettingsStore
from ..state import EngineState
from ..sync import service
from .deps import engine

router = APIRouter(prefix="/sync")


def _status(state: EngineState) -> dict[str, Any]:
    s = state.settings()
    body: dict[str, Any] = {"enabled": s.sync_enabled, "folder": s.sync_folder,
                            "interval_s": s.sync_interval_s}  # fmt: skip
    if state.sync is not None:
        body.update(state.sync.status())
    return body


@router.get("")
def status(state: EngineState = Depends(engine)) -> dict[str, Any]:
    state.require_unlocked()
    return _status(state)


class FolderBody(BaseModel):
    folder: str = Field(min_length=1, max_length=1000)


def _folder(raw: str) -> Path:
    p = Path(raw).expanduser()
    if not p.is_absolute():
        raise SyncError("Choose a folder (full path).", code="sync_folder_unavailable")
    return p


@router.post("/enable")
def enable(body: FolderBody, state: EngineState = Depends(engine)) -> dict[str, Any]:
    """Create the workspace in the folder (first computer) or reconnect to it."""
    state.refuse_in_demo("Sync")
    root = _folder(body.folder)
    if state.sync is not None:
        state.sync.stop()
        state.sync = None
    wid = service.connect(state.db, root)
    store = SettingsStore(state.db)
    store.save(store.load().model_copy(update={"sync_enabled": True, "sync_folder": str(root)}))
    audit.record(state.db, "sync.connected", details={"folder": str(root), "workspace": wid})
    state._start_sync(state.settings())  # noqa: SLF001
    try:
        state.sync.run_once()
    except SyncError:
        pass  # shown in the status; the loop retries
    return _status(state)


@router.post("/disable")
def disable(state: EngineState = Depends(engine)) -> dict[str, Any]:
    state.require_unlocked()
    if state.sync is not None:
        state.sync.stop()
        state.sync = None
    service.disconnect(state.db)
    store = SettingsStore(state.db)
    store.save(store.load().model_copy(update={"sync_enabled": False}))
    audit.record(state.db, "sync.disconnected")
    return _status(state)


@router.post("/now")
def sync_now(state: EngineState = Depends(engine)) -> dict[str, Any]:
    state.require_unlocked()
    if state.sync is None:
        raise SyncError("Sync is off.", code="sync_off")
    result = state.sync.run_once()
    return {**_status(state), "result": result}


class JoinBody(FolderBody):
    password: str = Field(min_length=1, max_length=1024)
    username: str | None = Field(default=None, max_length=64)


@router.post("/join")
def join(body: JoinBody, state: EngineState = Depends(engine)) -> dict[str, Any]:
    """From the first-run screen of a new installation: copy the workspace from the folder."""
    state.join_workspace(_folder(body.folder), body.password, body.username)
    return _status(state)
