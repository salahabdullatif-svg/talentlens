"""Persistent processing queue (Section 6, step 1: "bulk import with a visible queue").

Jobs live in the encrypted database, so an import survives a restart. Each job runs in
two phases: local text extraction (sandboxed process, OCR when needed) and AI structuring.
The text is stored after phase 1, so a retry never repeats OCR.

Outcomes:
- parsing error → document failed (no retry, except a timeout: retried twice, each time with
  twice as long, 3 → 6 → 12 minutes, for designed or scanned PDFs that need OCR on every page);
- AI unavailable (no key, local-only mode, spending cap) → job *blocked*, document
  *waiting*; blocked jobs resume when the condition changes (`resume_blocked`);
- transient AI error or failed OCR → retried with exponential backoff, at most MAX_ATTEMPTS
  times.
"""

from __future__ import annotations

import json
import logging
import threading
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

from ..db.database import Database
from ..errors import LLMCallFailed, LLMNotConfigured, LocalOnlyMode, SpendCapExceeded
from ..extraction.extractor import Extractor
from ..ingest.extract import ExtractionError
from ..ingest.model import ExtractedDocument, Finding, Page
from ..ingest.ocr import find_tesseract
from ..ingest.sandbox import extract_isolated
from ..security.injection import scan, strip_smuggling
from ..text.language import detect_language
from . import store

log = logging.getLogger(__name__)

MAX_ATTEMPTS = 4
EXTRACT_TIMEOUTS = (180, 360, 720)  # seconds, by attempt; OCR of a long scan is the slow case
BACKOFF_SECONDS = 30
PAUSE_KEY = "queue.paused"
BLOCKING_CODES = {"llm_auth_failed", "llm_forbidden", "llm_model_not_found"}


def _ts(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


class ProcessingQueue:
    def __init__(
        self,
        db: Database,
        extractor_factory: Callable[[], Extractor],
        tesseract: str | None = None,
        workers: int = 2,
        extract_fn: Callable[..., ExtractedDocument] = extract_isolated,
    ):
        self.db = db
        self.extractor_factory = extractor_factory
        self.tesseract = tesseract
        self.workers = workers
        self.extract_fn = extract_fn
        self._stop = threading.Event()
        self._wake = threading.Event()
        self._threads: list[threading.Thread] = []
        # Jobs left "running" by a crash or a lock go back to pending.
        db.execute("UPDATE jobs SET status = 'pending' WHERE status = 'running'")
        db.execute("UPDATE documents SET status = 'queued' WHERE status = 'processing'")

    # --- control --------------------------------------------------------------------

    def start(self) -> None:
        for i in range(self.workers):
            t = threading.Thread(target=self._loop, name=f"tl-queue-{i}", daemon=True)
            t.start()
            self._threads.append(t)

    def stop(self, timeout: float = 10) -> None:
        self._stop.set()
        self._wake.set()
        for t in self._threads:
            t.join(timeout)
        self._threads.clear()

    def wake(self) -> None:
        self._wake.set()

    @property
    def paused(self) -> bool:
        row = self.db.query_one("SELECT value_json FROM settings WHERE key = ?", (PAUSE_KEY,))
        return bool(row and json.loads(row["value_json"]))

    def set_paused(self, paused: bool) -> None:
        self.db.execute(
            "INSERT INTO settings(key, value_json) VALUES (?, ?) ON CONFLICT(key)"
            " DO UPDATE SET value_json = excluded.value_json",
            (PAUSE_KEY, json.dumps(paused)),
        )
        if not paused:
            self.wake()

    def resume_blocked(self) -> int:
        cur = self.db.execute(
            "UPDATE jobs SET status = 'pending', next_run_at = ?, updated_at = ? WHERE status = 'blocked'",
            (_ts(datetime.now(UTC)), store.now()),
        )
        self.wake()
        return cur.rowcount

    def retry_failed(self) -> int:
        now = store.now()
        with self.db.transaction() as conn:
            ids = [
                r["document_id"]
                for r in conn.execute("SELECT document_id FROM jobs WHERE status = 'failed'")
            ]
            conn.execute(
                "UPDATE jobs SET status = 'pending', attempts = 0, next_run_at = ?, updated_at = ?"
                " WHERE status IN ('failed', 'blocked')",
                (now, now),
            )
            for doc_id in ids:
                conn.execute(
                    "UPDATE documents SET status = 'queued', error_code = NULL, error_message = NULL"
                    " WHERE id = ?",
                    (doc_id,),
                )
        self.wake()
        return len(ids)

    def stats(self) -> dict[str, Any]:
        jobs = {
            r["status"]: r["n"]
            for r in self.db.query("SELECT status, count(*) AS n FROM jobs GROUP BY status")
        }
        docs = {
            r["status"]: r["n"]
            for r in self.db.query(
                "SELECT status, count(*) AS n FROM documents WHERE deleted_at IS NULL GROUP BY status"
            )
        }
        blocked = self.db.query_one(
            "SELECT last_error FROM jobs WHERE status = 'blocked' ORDER BY updated_at DESC LIMIT 1"
        )
        reviews = self.db.query_one("SELECT count(*) AS n FROM review_items WHERE status = 'open'")[
            "n"
        ]
        return {
            "paused": self.paused,
            "jobs": jobs,
            "documents": docs,
            "blocked_reason": blocked["last_error"] if blocked else None,
            "open_reviews": reviews,
            "running": self.running,
        }

    @property
    def running(self) -> bool:
        return any(t.is_alive() for t in self._threads)

    # --- work -----------------------------------------------------------------------

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                did = False if self.paused else self.process_next()
            except Exception:  # never let the worker die; the job is marked by process_next
                log.exception("queue worker error")
                did = False
            if not did:
                self._wake.wait(2.0)
                self._wake.clear()

    def claim(self) -> dict | None:
        now = _ts(datetime.now(UTC))
        with self.db.transaction() as conn:
            row = conn.execute(
                "SELECT id, document_id, attempts FROM jobs WHERE status = 'pending'"
                " AND next_run_at <= ? ORDER BY next_run_at, created_at LIMIT 1",
                (now,),
            ).fetchone()
            if not row:
                return None
            conn.execute(
                "UPDATE jobs SET status = 'running', attempts = attempts + 1, updated_at = ?"
                " WHERE id = ?",
                (now, row["id"]),
            )
            conn.execute(
                "UPDATE documents SET status = 'processing', updated_at = ? WHERE id = ?",
                (now, row["document_id"]),
            )
            return {
                "id": row["id"],
                "document_id": row["document_id"],
                "attempts": row["attempts"] + 1,
            }

    def process_next(self) -> bool:
        job = self.claim()
        if not job:
            return False
        try:
            self._process(job)
        except Exception as exc:  # unexpected: fail the job, keep the worker alive
            log.exception("job %s failed", job["id"])
            self._finish(job, "failed", "internal_error", f"{type(exc).__name__}: {exc}"[:300])
        return True

    def _finish(self, job: dict, status: str, code: str | None, message: str | None = None) -> None:
        doc_status = {
            "done": "done",
            "failed": "failed",
            "blocked": "waiting",
            "pending": "queued",
        }[status]
        now = store.now()
        with self.db.transaction() as conn:
            conn.execute(
                "UPDATE jobs SET status = ?, last_error = ?, updated_at = ? WHERE id = ?",
                (status, code, now, job["id"]),
            )
            if status != "done":  # done: save_extraction already updated the document
                conn.execute(
                    "UPDATE documents SET status = ?, error_code = ?, error_message = ?,"
                    " updated_at = ? WHERE id = ?",
                    (doc_status, code, message, now, job["document_id"]),
                )

    def _retry_later(self, job: dict, code: str, message: str) -> None:
        if job["attempts"] >= MAX_ATTEMPTS:
            self._finish(job, "failed", code, message)
            return
        delay = BACKOFF_SECONDS * 2 ** (job["attempts"] - 1)
        when = _ts(datetime.now(UTC) + timedelta(seconds=delay))
        self.db.execute(
            "UPDATE jobs SET status = 'pending', next_run_at = ?, last_error = ?, updated_at = ?"
            " WHERE id = ?",
            (when, code, store.now(), job["id"]),
        )
        self.db.execute(
            "UPDATE documents SET status = 'queued', error_code = ?, error_message = ? WHERE id = ?",
            (code, message, job["document_id"]),
        )

    def _load_or_extract(self, job: dict) -> tuple[ExtractedDocument, list[Finding]] | None:
        row = self.db.query_one(
            "SELECT filename, pages_json, findings_json, quality, warnings_json, file_type"
            " FROM documents WHERE id = ?",
            (job["document_id"],),
        )
        if row["pages_json"]:
            doc = ExtractedDocument(
                file_type=row["file_type"] or "",
                pages=[Page.model_validate(p) for p in json.loads(row["pages_json"])],
                quality=row["quality"] or 0.0,
                warnings=json.loads(row["warnings_json"]),
            )
            return doc, [Finding.model_validate(f) for f in json.loads(row["findings_json"])]
        data = store.document_blob(self.db, job["document_id"])
        try:
            attempt = min(job["attempts"], len(EXTRACT_TIMEOUTS))
            doc = self.extract_fn(
                data,
                row["filename"],
                find_tesseract(self.tesseract),
                timeout=EXTRACT_TIMEOUTS[attempt - 1],
            )
        except ExtractionError as exc:
            if exc.code in ("timeout", "worker_crashed") and job["attempts"] < len(
                EXTRACT_TIMEOUTS
            ):
                self._retry_later(job, exc.code, exc.message)
            else:
                self._finish(job, "failed", exc.code, exc.message)
            return None
        if "ocr_failed" in doc.warnings:
            # A page needed OCR and OCR failed (often a busy machine). Its text layer is
            # unreliable — possibly a broken font map that de-identification cannot read —
            # so try again later instead of sending it on; after MAX_ATTEMPTS it fails and
            # can be retried by hand.
            self._retry_later(job, "ocr_failed", "OCR failed on a page that needs it.")
            return None
        findings = scan(doc)
        doc = strip_smuggling(doc)  # recorded above; never stored or sent to a model
        self.db.execute(
            "UPDATE documents SET file_type = ?, page_count = ?, pages_json = ?, quality = ?,"
            " language = ?, ocr_used = ?, findings_json = ?, warnings_json = ?, updated_at = ?"
            " WHERE id = ?",
            (
                doc.file_type,
                len(doc.pages),
                json.dumps([p.model_dump() for p in doc.pages], ensure_ascii=False),
                doc.quality,
                detect_language(doc.text).primary,
                int(any(p.method == "ocr" for p in doc.pages)),
                json.dumps([f.model_dump() for f in findings], ensure_ascii=False),
                json.dumps(doc.warnings, ensure_ascii=False),
                store.now(),
                job["document_id"],
            ),
        )
        return doc, findings

    def _process(self, job: dict) -> None:
        loaded = self._load_or_extract(job)
        if loaded is None:
            return
        doc, findings = loaded
        try:
            extractor = self.extractor_factory()
            outcome = extractor.extract(doc, findings, store.recent_corrections(self.db))
        except (LLMNotConfigured, LocalOnlyMode, SpendCapExceeded) as exc:
            self._finish(job, "blocked", exc.code, exc.message)
            return
        except LLMCallFailed as exc:
            if exc.code in BLOCKING_CODES:  # needs the user (key, model setting): wait
                self._finish(job, "blocked", exc.code, exc.message)
            elif exc.code in (
                "llm_refused",
                "llm_invalid_output",
                "llm_bad_request",
                "llm_truncated",
            ):
                self._finish(job, "failed", exc.code, exc.message)
            else:
                self._retry_later(job, exc.code, exc.message)
            return
        except Exception as exc:  # network errors from the SDK and similar
            self._retry_later(job, "llm_error", f"{type(exc).__name__}: {exc}"[:300])
            return
        store.save_extraction(self.db, job["document_id"], outcome)
        self._finish(job, "done", None)
