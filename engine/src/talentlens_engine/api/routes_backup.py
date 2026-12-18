"""Encrypted backups: list, create, verify and restore (Section 5)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from .. import backup
from ..privacy.maintenance import backup_dir
from ..state import EngineState
from .deps import engine

router = APIRouter()


class BackupFile(BaseModel):
    path: str = Field(min_length=1, max_length=2000)
    password: str = Field(min_length=1, max_length=1024)
    username: str | None = Field(default=None, max_length=64)  # with user accounts


def _file(path: str) -> Path:
    p = Path(path).expanduser()
    if p.suffix != backup.SUFFIX or not p.is_file():
        raise backup.BackupError("Choose a .tlbackup file made by TalentLens.")
    return p


def _dir(state: EngineState) -> Path:
    return backup_dir(state.settings(), state.data_dir)


@router.get("/backups")
def list_backups(state: EngineState = Depends(engine)) -> dict[str, Any]:
    state.require_unlocked()
    if state.demo:
        return {"dir": "", "auto": False, "keep": 0, "items": [], "demo": True}
    s = state.settings()
    dest = _dir(state)
    items = backup.list_backups(dest) if dest.exists() else []
    return {"dir": str(dest), "auto": s.backup_auto, "keep": s.backup_keep, "items": items}


@router.post("/backups")
def create_backup(state: EngineState = Depends(engine)) -> dict[str, Any]:
    state.require_unlocked()
    state.refuse_in_demo("Backing up")
    return backup.create(state.db, state.data_dir, _dir(state), reason="manual",
                         keep=state.settings().backup_keep)  # fmt: skip


@router.post("/backups/verify")
def verify_backup(body: BackupFile, state: EngineState = Depends(engine)) -> dict[str, Any]:
    """Works while locked too: nothing current is opened or changed."""
    return state.verify_backup(_file(body.path), body.password, body.username)


@router.post("/backups/restore")
def restore_backup(body: BackupFile, state: EngineState = Depends(engine)) -> dict[str, Any]:
    kept = state.restore(_file(body.path), body.password, body.username)
    return {"status": "restored", "previous_data": str(kept)}
