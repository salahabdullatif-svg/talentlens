"""Daily privacy housekeeping while the vault is unlocked: the retention policy (when
automatic) and a fairness snapshot per job, so the monitor has a periodic record."""

from __future__ import annotations

import threading
from collections.abc import Callable
from datetime import UTC, datetime

from ..db.database import Database
from ..settings_store import AppSettings
from . import data, fairness


def run_once(db: Database, settings: AppSettings) -> dict[str, int]:
    today = datetime.now(UTC).date().isoformat()
    done = {"retention": 0, "snapshots": 0}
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
    def __init__(self, db: Database, settings: Callable[[], AppSettings], interval_s: float = 3600):
        self.db, self.settings, self.interval = db, settings, interval_s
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
                run_once(self.db, self.settings())
            except Exception:  # noqa: BLE001 - a locked vault or a busy database; retry later
                pass
            self._stop.wait(self.interval)
