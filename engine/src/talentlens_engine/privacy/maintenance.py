"""Daily housekeeping while the vault is unlocked: an encrypted backup (when automatic), the
retention policy (when automatic) and a fairness snapshot per job."""

from __future__ import annotations

import threading
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

from .. import backup
from ..db.database import Database
from ..settings_store import AppSettings
from . import data, fairness


def backup_dir(settings: AppSettings, data_dir: Path) -> Path:
    return (
        Path(settings.backup_dir).expanduser()
        if settings.backup_dir
        else backup.default_dir(data_dir)
    )


def run_once(db: Database, settings: AppSettings, data_dir: Path | None = None) -> dict[str, int]:
    today = datetime.now(UTC).date().isoformat()
    done = {"retention": 0, "snapshots": 0, "backups": 0}
    if data_dir is not None and settings.backup_auto:
        dest = backup_dir(settings, data_dir)
        existing = backup.list_backups(dest) if dest.exists() else []
        if backup.due(existing[0]["created_at"] if existing else None):
            backup.create(db, data_dir, dest, reason="auto", keep=settings.backup_keep)
            done["backups"] = 1
    last = data.last_run(db)
    if settings.retention_auto and (not last or last["at"][:10] < today):
        done["retention"] = data.apply(db, settings)["processed"]
    for j in db.query(
        "SELECT j.id FROM job_profiles j WHERE j.status = 'open'"
        " AND (EXISTS (SELECT 1 FROM applications a WHERE a.job_id = j.id)"
        "      OR EXISTS (SELECT 1 FROM match_runs m WHERE m.job_id = j.id))"
        " AND NOT EXISTS (SELECT 1 FROM fairness_reports f WHERE f.job_id = j.id"
        "      AND substr(f.created_at, 1, 10) = ?)",
        (today,),
    ):
        fairness.snapshot(db, j["id"])
        done["snapshots"] += 1
    return done


class Maintenance:
    def __init__(self, db: Database, settings: Callable[[], AppSettings], interval_s: float = 3600,
                 data_dir: Path | None = None):  # fmt: skip
        self.db, self.settings, self.interval = db, settings, interval_s
        self.data_dir = data_dir
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        self._thread = threading.Thread(target=self._loop, name="privacy-maintenance", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                run_once(self.db, self.settings(), self.data_dir)
            except Exception:  # noqa: BLE001 - a locked vault or a busy database; retry later
                pass
            self._stop.wait(self.interval)
