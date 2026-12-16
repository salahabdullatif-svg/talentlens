"""Automatic CV sources: watched folders and IMAP mailboxes (Section 6, step 1)."""

from __future__ import annotations

import email
import email.policy
import imaplib
import json
import logging
import os
import ssl
import threading
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from ..db.database import Database
from ..ingest.extract import MAX_BYTES
from ..library import store
from ..library.importers import expand_upload
from ..security.secrets import SecretStore

log = logging.getLogger(__name__)

INTERVALS = {"folder": 60, "imap": 300}  # seconds between automatic checks
MAX_FILES_PER_CHECK = 200
MAX_MESSAGE_BYTES = 40 * 1024 * 1024


def imap_secret_name(source_id: str) -> str:
    return f"source.imap.{source_id}.password"


def _seen(db: Database, source_id: str, ref: str) -> bool:
    return bool(
        db.query_one(
            "SELECT 1 AS x FROM source_seen WHERE source_id = ? AND ref = ?", (source_id, ref)
        )
    )


def _mark_seen(db: Database, source_id: str, ref: str) -> None:
    db.execute("INSERT OR IGNORE INTO source_seen(source_id, ref) VALUES (?, ?)", (source_id, ref))


def _ingest(db: Database, source_id: str, ref: str, name: str, data: bytes) -> tuple[int, int]:
    exp = expand_upload(data, name)
    for fname, content, kind in exp.files:
        store.add_document(db, content, fname, kind, source_id=source_id, source_ref=ref)
    return len(exp.files), len(exp.rejected)


def check_folder(db: Database, source: dict) -> dict[str, int]:
    cfg = json.loads(source["config_json"])
    root = Path(cfg["path"])
    if not root.is_dir():
        raise FileNotFoundError(f"Folder not found: {root}")
    pattern = "**/*" if cfg.get("recursive", True) else "*"
    added = rejected = scanned = 0
    for path in sorted(root.glob(pattern)):
        if scanned >= MAX_FILES_PER_CHECK:
            break
        if not path.is_file() or path.name.startswith((".", "~$")) or path.is_symlink():
            continue
        st = path.stat()
        if st.st_size == 0 or st.st_size > MAX_BYTES * 4:
            continue
        rel = path.relative_to(root).as_posix()
        ref = f"{rel}|{st.st_size}|{st.st_mtime_ns}"
        if _seen(db, source["id"], ref):
            continue
        scanned += 1
        a, r = _ingest(db, source["id"], rel, path.name, path.read_bytes())
        added, rejected = added + a, rejected + r
        _mark_seen(db, source["id"], ref)
    return {"added": added, "rejected": rejected}


def check_imap(db: Database, source: dict, secrets: SecretStore, connect=None) -> dict[str, int]:
    cfg = json.loads(source["config_json"])
    password = secrets.get(imap_secret_name(source["id"]))
    if not password:
        raise PermissionError("Mailbox password is not set.")
    if connect is None:

        def connect(host: str, port: int) -> Any:
            return imaplib.IMAP4_SSL(
                host, port, ssl_context=ssl.create_default_context(), timeout=60
            )

    conn = connect(cfg["host"], int(cfg.get("port", 993)))
    added = rejected = 0
    try:
        conn.login(cfg["username"], password)
        typ, _ = conn.select(cfg.get("folder", "INBOX"), readonly=True)
        if typ != "OK":
            raise FileNotFoundError(f"Mailbox folder not found: {cfg.get('folder', 'INBOX')}")
        _, data = conn.response("UIDVALIDITY")
        validity = data[0].decode() if data and data[0] else "0"
        since = (datetime.now(UTC) - timedelta(days=int(cfg.get("since_days", 30)))).strftime(
            "%d-%b-%Y"
        )
        typ, data = conn.uid("SEARCH", None, f"SINCE {since}")
        uids = data[0].split() if typ == "OK" and data and data[0] else []
        for uid in uids[-MAX_FILES_PER_CHECK:]:
            ref = f"{validity}:{uid.decode()}"
            if _seen(db, source["id"], ref):
                continue
            typ, data = conn.uid("FETCH", uid, "(RFC822.SIZE)")
            size = 0
            if typ == "OK" and data and data[0]:
                raw = data[0] if isinstance(data[0], bytes) else data[0][0]
                digits = raw.split(b"RFC822.SIZE")[-1].strip(b" ()")
                size = int(digits) if digits.isdigit() else 0
            if size > MAX_MESSAGE_BYTES:
                _mark_seen(db, source["id"], ref)
                rejected += 1
                continue
            typ, data = conn.uid("FETCH", uid, "(BODY.PEEK[])")
            if typ != "OK" or not data or not isinstance(data[0], tuple):
                continue
            msg = email.message_from_bytes(data[0][1], policy=email.policy.default)
            msg_id = str(msg.get("Message-ID", ref))
            for part in msg.walk():
                fname = part.get_filename()
                if not fname or part.is_multipart():
                    continue
                payload = part.get_payload(decode=True) or b""
                a, r = _ingest(db, source["id"], msg_id, fname, payload)
                added, rejected = added + a, rejected + r
            _mark_seen(db, source["id"], ref)
    finally:
        try:
            conn.logout()
        except Exception:
            pass
    return {"added": added, "rejected": rejected}


class SourceManager:
    """Polls enabled sources in the background and records the result on each source."""

    def __init__(self, db: Database, secrets: SecretStore, on_added=None):
        self.db = db
        self.secrets = secrets
        self.on_added = on_added or (lambda: None)
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._lock = threading.Lock()

    def start(self) -> None:
        self._thread = threading.Thread(target=self._loop, name="tl-sources", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(10)

    def _loop(self) -> None:
        while not self._stop.wait(15):
            try:
                for src in self.db.query(
                    "SELECT * FROM sources WHERE enabled = 1 AND deleted_at IS NULL"
                ):
                    due = (
                        src["last_checked_at"] is None
                        or (
                            datetime.now(UTC)
                            - datetime.fromisoformat(src["last_checked_at"].replace("Z", "+00:00"))
                        ).total_seconds()
                        >= INTERVALS[src["kind"]]
                    )
                    if due and not self._stop.is_set():
                        self.check(src["id"])
            except Exception:
                log.exception("source polling failed")

    def check(self, source_id: str, connect=None) -> dict[str, Any]:
        with self._lock:  # one check at a time; a slow mailbox never runs twice
            src = self.db.query_one("SELECT * FROM sources WHERE id = ?", (source_id,))
            if not src:
                raise LookupError("source not found")
            error = None
            result = {"added": 0, "rejected": 0}
            try:
                if src["kind"] == "folder":
                    result = check_folder(self.db, src)
                else:
                    result = check_imap(self.db, src, self.secrets, connect)
            except Exception as exc:
                error = f"{type(exc).__name__}: {exc}"[:300]
                if isinstance(exc, imaplib.IMAP4.error):
                    error = "Mailbox login or command failed. Check the server, user and password."
            self.db.execute(
                "UPDATE sources SET last_checked_at = ?, last_error = ?, updated_at = ? WHERE id = ?",
                (store.now(), error, store.now(), source_id),
            )
            if result["added"]:
                self.on_added()
            return {**result, "error": error}


def default_inbox_folder() -> str:
    return str(Path(os.path.expanduser("~")) / "TalentLens Inbox")
