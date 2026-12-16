"""Watched folders, IMAP mailboxes and the CSV/Excel importer."""

from __future__ import annotations

import json
import secrets as pysecrets
import time
from pathlib import Path
from typing import Any, Literal

from fastapi import APIRouter, Depends, File, UploadFile
from pydantic import BaseModel, Field

from .. import audit
from ..errors import EngineError
from ..library import store
from ..library.importers import FIELDS, guess_mapping, read_table, row_to_candidate
from ..sources import default_inbox_folder, imap_secret_name
from ..state import EngineState
from .deps import engine
from .routes_library import NotFound

router = APIRouter()


class InvalidInput(EngineError):
    status_code = 422
    code = "invalid_input"


class FolderConfig(BaseModel):
    path: str = Field(min_length=1, max_length=1024)
    recursive: bool = True


class ImapConfig(BaseModel):
    host: str = Field(min_length=3, max_length=255, pattern=r"^[A-Za-z0-9.\-]+$")
    port: int = Field(default=993, ge=1, le=65535)
    username: str = Field(min_length=1, max_length=255)
    folder: str = Field(default="INBOX", min_length=1, max_length=255)
    since_days: int = Field(default=30, ge=1, le=3650)


class SourceBody(BaseModel):
    kind: Literal["folder", "imap"]
    name: str = Field(min_length=1, max_length=100)
    enabled: bool = True
    config: dict[str, Any]
    password: str | None = Field(default=None, max_length=512)  # IMAP only, goes to the keychain


def _validate(body: SourceBody) -> dict[str, Any]:
    try:
        if body.kind == "folder":
            cfg = FolderConfig.model_validate(body.config)
            if not Path(cfg.path).expanduser().is_dir():
                raise InvalidInput("The folder does not exist.", code="folder_not_found")
            cfg.path = str(Path(cfg.path).expanduser().resolve())
            return cfg.model_dump()
        return ImapConfig.model_validate(body.config).model_dump()
    except ValueError as exc:
        raise InvalidInput(str(exc)[:300]) from exc


def _public(row: dict, state: EngineState) -> dict[str, Any]:
    row = dict(row)
    row["config"] = json.loads(row.pop("config_json"))
    row["enabled"] = bool(row["enabled"])
    if row["kind"] == "imap":
        row["password_set"] = bool(state.secrets.get(imap_secret_name(row["id"])))
    row["documents"] = state.db.query_one(
        "SELECT count(*) AS n FROM documents WHERE source_id = ?", (row["id"],)
    )["n"]
    return row


@router.get("/sources")
def list_sources(state: EngineState = Depends(engine)) -> dict[str, Any]:
    rows = state.db.query("SELECT * FROM sources WHERE deleted_at IS NULL ORDER BY created_at")
    return {"items": [_public(r, state) for r in rows], "suggested_folder": default_inbox_folder()}


def _save_password(state: EngineState, source_id: str, password: str | None) -> None:
    if password:
        state.secrets.set(imap_secret_name(source_id), password)


@router.post("/sources")
def create_source(body: SourceBody, state: EngineState = Depends(engine)) -> dict[str, Any]:
    state.require_unlocked()
    cfg = _validate(body)
    sid = store.new_id()
    state.db.execute(
        "INSERT INTO sources(id, kind, name, config_json, enabled) VALUES (?,?,?,?,?)",
        (sid, body.kind, body.name.strip(), json.dumps(cfg), int(body.enabled)),
    )
    if body.kind == "imap":
        _save_password(state, sid, body.password)
    audit.record(
        state.db, "source.created", entity_type="source", entity_id=sid, details={"kind": body.kind}
    )
    return _public(state.db.query_one("SELECT * FROM sources WHERE id = ?", (sid,)), state)


@router.put("/sources/{source_id}")
def update_source(source_id: str, body: SourceBody, state: EngineState = Depends(engine)) -> dict:
    row = state.db.query_one(
        "SELECT * FROM sources WHERE id = ? AND deleted_at IS NULL", (source_id,)
    )
    if not row:
        raise NotFound("Source not found.")
    if row["kind"] != body.kind:
        raise InvalidInput("The kind of a source cannot change.")
    cfg = _validate(body)
    state.db.execute(
        "UPDATE sources SET name = ?, config_json = ?, enabled = ?, updated_at = ? WHERE id = ?",
        (body.name.strip(), json.dumps(cfg), int(body.enabled), store.now(), source_id),
    )
    if body.kind == "imap":
        _save_password(state, source_id, body.password)
    audit.record(state.db, "source.updated", entity_type="source", entity_id=source_id)
    return _public(state.db.query_one("SELECT * FROM sources WHERE id = ?", (source_id,)), state)


@router.delete("/sources/{source_id}")
def delete_source(source_id: str, state: EngineState = Depends(engine)) -> dict[str, str]:
    state.db.execute(
        "UPDATE sources SET deleted_at = ?, enabled = 0 WHERE id = ?", (store.now(), source_id)
    )
    state.secrets.delete(imap_secret_name(source_id))
    audit.record(state.db, "source.deleted", entity_type="source", entity_id=source_id)
    return {"status": "deleted"}


@router.post("/sources/{source_id}/check")
def check_source(source_id: str, state: EngineState = Depends(engine)) -> dict[str, Any]:
    state.require_unlocked()
    assert state.sources is not None
    try:
        result = state.sources.check(source_id)
    except LookupError as exc:
        raise NotFound("Source not found.") from exc
    if state.queue:
        state.queue.wake()
    return result


# --- CSV / Excel import ------------------------------------------------------------------

_PENDING: dict[str, tuple[float, Any]] = {}  # token -> (created, Table); memory only
_TTL = 30 * 60


def _gc() -> None:
    for token in [t for t, (at, _) in _PENDING.items() if time.monotonic() - at > _TTL]:
        _PENDING.pop(token, None)


@router.post("/import/tabular/preview")
async def tabular_preview(
    file: UploadFile = File(...), state: EngineState = Depends(engine)
) -> dict[str, Any]:
    state.require_unlocked()
    data = await file.read(50 * 1024 * 1024 + 1)
    if len(data) > 50 * 1024 * 1024:
        raise InvalidInput("Spreadsheet is larger than 50 MB.", code="file_too_large")
    try:
        table = read_table(data, file.filename or "")
    except Exception as exc:
        raise InvalidInput(
            f"Cannot read this spreadsheet: {exc}"[:300], code="unreadable_table"
        ) from exc
    _gc()
    token = pysecrets.token_urlsafe(16)
    _PENDING[token] = (time.monotonic(), table)
    return {
        "token": token,
        "columns": table.columns,
        "rows": table.rows[:10],
        "total": len(table.rows),
        "fields": FIELDS,
        "suggested": guess_mapping(table.columns),
    }


class CommitBody(BaseModel):
    token: str
    mapping: dict[str, str]  # column -> field


@router.post("/import/tabular/commit")
def tabular_commit(body: CommitBody, state: EngineState = Depends(engine)) -> dict[str, Any]:
    state.require_unlocked()
    _gc()
    entry = _PENDING.pop(body.token, None)
    if not entry:
        raise InvalidInput("The preview expired; upload the file again.", code="preview_expired")
    table = entry[1]
    mapping = {c: f for c, f in body.mapping.items() if f in FIELDS and c in table.columns}
    if not mapping:
        raise InvalidInput("Map at least one column.", code="empty_mapping")
    created = updated = skipped = duplicates = 0
    for row in table.rows:
        parsed = row_to_candidate(dict(zip(table.columns, row, strict=False)), mapping)
        if not parsed:
            skipped += 1
            continue
        saved = store.create_manual_candidate(state.db, *parsed, origin="manual")
        if saved.match.kind == "same":
            updated += 1
        else:
            created += 1
        duplicates += saved.match.kind == "possible"
    audit.record(
        state.db,
        "import.tabular",
        details={
            "created": created,
            "updated": updated,
            "skipped": skipped,
            "fields": sorted(set(mapping.values())),
        },
    )
    return {
        "created": created,
        "updated": updated,
        "skipped": skipped,
        "possible_duplicates": duplicates,
    }
