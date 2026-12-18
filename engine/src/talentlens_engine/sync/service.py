"""Background sync loop and the operations behind Settings → Sync (ADR-056)."""

from __future__ import annotations

import threading
import uuid
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from ..db.database import Database
from ..errors import EngineError, SyncError
from . import engine as se
from .tables import drop_triggers, install_triggers

SNAPSHOT_EVERY = timedelta(hours=24)


def _now() -> datetime:
    return datetime.now(UTC)


def connect(db: Database, root: Path) -> str:
    """Link this database to a sync folder: create the workspace there, or reconnect to the
    one it already belongs to. Returns the workspace id."""
    root.mkdir(parents=True, exist_ok=True)
    folder = se.Folder(root)
    manifest = folder.read_manifest()
    with db.transaction() as conn:
        wid = se.workspace_id(conn)
        if manifest is not None and manifest["workspace"] != wid:
            raise SyncError(
                "This folder holds another TalentLens workspace. To use it on this computer,"
                " join it from the lock screen of a new installation.",
                code="sync_other_workspace",
            )
        if wid is None:
            wid = uuid.uuid4().hex
            conn.execute(
                "INSERT INTO workspace_meta(key, value) VALUES ('workspace_id', ?)", (wid,)
            )
        install_triggers(conn)
    if manifest is None:
        folder.create(wid)
    return wid


def disconnect(db: Database) -> None:
    """Stop recording changes. Clocks and tombstones stay for a later reconnect."""
    with db.transaction() as conn:
        drop_triggers(conn)
        conn.execute("DELETE FROM sync_outbox")


class SyncService:
    def __init__(
        self,
        db: Database,
        key: bytes,
        root: Path,
        vault_path: Path,
        interval_s: int,
        on_users: Callable[[], None],
        on_candidates: Callable[[set[str]], None],
    ):
        self.db = db
        self.root = root
        self.vault_path = vault_path
        self.interval_s = interval_s
        self._db_key = key
        self._on_users = on_users
        self._on_candidates = on_candidates
        self._stop = threading.Event()
        self._wake = threading.Event()
        self._run_lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self.last_run: str | None = None
        self.last_ok: str | None = None
        self.last_error: dict[str, str] | None = None
        self.last_sent = 0
        self.last_received = 0
        with db.transaction() as conn:
            install_triggers(conn)  # the schema may have changed since the last start

    # --- loop ---------------------------------------------------------------------------
    def start(self) -> None:
        self._thread = threading.Thread(target=self._loop, name="sync", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._wake.set()
        if self._thread and self._thread is not threading.current_thread():
            self._thread.join(timeout=30)

    def wake(self) -> None:
        self._wake.set()

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                self.run_once()
            except Exception:
                pass  # recorded in last_error; retried next time
            self._wake.wait(self.interval_s)
            self._wake.clear()

    # --- one round ----------------------------------------------------------------------
    def run_once(self) -> dict[str, Any]:
        with self._run_lock:
            self.last_run = _now().isoformat()
            try:
                result = self._round()
            except EngineError as exc:
                self.last_error = {"code": exc.code, "message": exc.message}
                raise
            except OSError as exc:
                self.last_error = {
                    "code": "sync_folder_unavailable",
                    "message": f"The sync folder cannot be reached ({exc.__class__.__name__}).",
                }
                raise SyncError(self.last_error["message"], code="sync_folder_unavailable") from exc
            self.last_error = None
            self.last_ok = self.last_run
            return result

    def _round(self) -> dict[str, Any]:
        folder = se.Folder(self.root)
        manifest = folder.read_manifest()
        with self.db.transaction() as conn:
            wid = se.workspace_id(conn)
            device = se.local_get(conn, "device_id")
        if manifest is None or manifest["workspace"] != wid:
            raise SyncError(
                "The sync folder is missing or belongs to another workspace.",
                code="sync_folder_unavailable",
            )
        key = se.sync_key(self._db_key, wid)
        se.publish_keys(folder, device, self.vault_path)
        sent = se.export(self.db, folder, key, wid)
        received = se.import_changes(self.db, folder, key, wid, self.db.schema_version() or "")
        if received.users:
            self._on_users()
            se.publish_keys(folder, device, self.vault_path)
        if received.candidates:
            self._on_candidates(received.candidates)
        snap = self._snapshot_if_due(folder)
        # Rounds are not written to the audit log: the entry would itself be the next
        # round's change. Connecting, disconnecting and joining are.
        self.last_sent, self.last_received = sent, received.applied
        return {"sent": sent, "received": received.applied, "snapshot": bool(snap)}

    def _snapshot_if_due(self, folder: se.Folder) -> dict | None:
        with self.db.transaction() as conn:
            last = se.local_get(conn, "sync_snapshot_at")
        if last and _now() - datetime.fromisoformat(last) < SNAPSHOT_EVERY:
            return None
        meta = se.write_snapshot(self.db, folder)
        with self.db.transaction() as conn:
            se.local_set(conn, "sync_snapshot_at", _now().isoformat())
        return meta

    # --- status ---------------------------------------------------------------------------
    def status(self) -> dict[str, Any]:
        with self.db.transaction() as conn:
            device = se.local_get(conn, "device_id")
            pending = conn.execute("SELECT count(*) FROM sync_outbox").fetchone()[0]
            peers = [
                {"device": r[0], "last_seq": r[1], "last_seen": r[2]}
                for r in conn.execute(
                    "SELECT device_id, last_seq, last_seen FROM sync_peers ORDER BY last_seen DESC"
                ).fetchall()
            ]
            snapshot_at = se.local_get(conn, "sync_snapshot_at")
        return {
            "device": device,
            "folder": str(self.root),
            "pending": pending,
            "peers": peers,
            "last_run": self.last_run,
            "last_ok": self.last_ok,
            "last_error": self.last_error,
            "last_sent": self.last_sent,
            "last_received": self.last_received,
            "snapshot_at": snapshot_at,
        }
